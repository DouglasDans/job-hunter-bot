import logging
import re
import time

import httpx
from notion_client import Client

from .models import EnrichedJob
from .scorer import signaled_modality

logger = logging.getLogger(__name__)

_MAX_TEXT = 2000
_RETRY_DELAY_SECONDS = 5
_MAX_BLOCKS_PER_REQUEST = 100

_SOURCE_MAP = {
    "indeed": "Indeed",
    "linkedin": "LinkedIn",
    "greenhouse": "Greenhouse",
    "lever": "Lever",
    "gupy": "Gupy",
}


def _rich_text(content: str) -> dict:
    return {"rich_text": [{"type": "text", "text": {"content": content[:_MAX_TEXT]}}]}


def _fmt(n: float) -> str:
    return f"{n:,.0f}".replace(",", ".")


def _salary(enriched: EnrichedJob) -> str:
    job = enriched.job
    if job.salary_min and job.salary_max:
        return f"{_fmt(job.salary_min)} - {_fmt(job.salary_max)}"
    if job.salary_min:
        return f"{_fmt(job.salary_min)}+"
    if job.salary_max:
        return f"até {_fmt(job.salary_max)}"
    return ""


def _token(content: str, *, bold: bool = False, italic: bool = False, code: bool = False) -> dict:
    return {
        "type": "text",
        "text": {"content": content[:_MAX_TEXT]},
        "annotations": {"bold": bold, "italic": italic, "code": code},
    }


def _strip_stray_markers(text: str) -> str:
    # marcador sem par nunca deve aparecer literal no Notion
    return text.replace("**", "").replace("*", "").replace("`", "")


def _parse_italic(text: str, *, bold: bool) -> list[dict]:
    parts = []
    for i, segment in enumerate(re.split(r"\*([^*]+)\*", text)):
        if i % 2:
            parts.append(_token(segment, bold=bold, italic=True))
        else:
            segment = _strip_stray_markers(segment)
            if segment:
                parts.append(_token(segment, bold=bold))
    return parts


def _parse_emphasis(text: str) -> list[dict]:
    parts = []
    for i, segment in enumerate(re.split(r"\*\*(.+?)\*\*", text)):
        if segment:
            parts.extend(_parse_italic(segment, bold=bool(i % 2)))
    return parts


def _parse_inline(text: str) -> list[dict]:
    parts: list[dict] = []
    for i, segment in enumerate(re.split(r"`([^`]+)`", text)):
        if not segment:
            continue
        if i % 2:
            parts.append(_token(segment, code=True))
        else:
            parts.extend(_parse_emphasis(segment))
    return parts or [_token("")]


def _line_to_block(line: str) -> dict | None:
    line = line.rstrip()
    if not line:
        return None
    if line.strip() == "---":
        return {"object": "block", "type": "divider", "divider": {}}
    if line.startswith("## "):
        return {
            "object": "block", "type": "heading_2",
            "heading_2": {"rich_text": _parse_inline(line[3:].strip())},
        }
    if line.startswith("### "):
        return {
            "object": "block", "type": "heading_3",
            "heading_3": {"rich_text": _parse_inline(line[4:].strip())},
        }
    if line.startswith("> "):
        return {
            "object": "block", "type": "quote",
            "quote": {"rich_text": _parse_inline(line[2:].strip())},
        }
    if re.match(r"^[-*] ", line):
        return {
            "object": "block", "type": "bulleted_list_item",
            "bulleted_list_item": {"rich_text": _parse_inline(line[2:].strip())},
        }
    m = re.match(r"^\d+\.\s+(.+)", line)
    if m:
        return {
            "object": "block", "type": "numbered_list_item",
            "numbered_list_item": {"rich_text": _parse_inline(m.group(1))},
        }
    return {
        "object": "block", "type": "paragraph",
        "paragraph": {"rich_text": _parse_inline(line)},
    }


_NESTABLE = ("bulleted_list_item", "numbered_list_item")


def _text_to_blocks(text: str) -> list[dict]:
    blocks: list[dict] = []
    for raw in text.split("\n"):
        stripped = raw.lstrip(" ")
        block = _line_to_block(stripped)
        if block is None:
            continue
        indent = len(raw) - len(stripped)
        parent = blocks[-1] if blocks else None
        if indent >= 2 and parent and parent["type"] in _NESTABLE:
            parent[parent["type"]].setdefault("children", []).append(block)
        else:
            blocks.append(block)
    return blocks or [{
        "object": "block", "type": "paragraph",
        "paragraph": {"rich_text": _parse_inline(text)},
    }]


def build_properties(enriched: EnrichedJob, ai_min_score: float = 0.0) -> dict:
    job = enriched.job
    stack = sorted(set(enriched.stack_hits + enriched.bonus_hits))

    props: dict = {
        "Nome": {"title": [{"type": "text", "text": {"content": job.title}}]},
        "Empresa": _rich_text(job.company),
        "URL": {"url": job.url},
        "Fonte": {"select": {"name": _SOURCE_MAP.get(job.source.lower(), job.source.capitalize())}},
        # Below the profile's minimum the LLM already advised against it: keep the
        # page (so dedup skips it next week) but out of the triage list.
        "Status": {
            "select": {
                "name": "Desconsiderado" if enriched.match_score < ai_min_score else "Não Inscrito"
            }
        },
        "Score": {"number": enriched.match_score},
        "Stack detectada": {"multi_select": [{"name": s} for s in stack]},
    }

    if job.location:
        props["Localização"] = _rich_text(job.location)

    modalidade = signaled_modality(job)
    if modalidade is None and job.is_remote is not None:
        modalidade = "Remoto" if job.is_remote else "Presencial"
    if modalidade:
        props["Modalidade"] = {"select": {"name": modalidade}}

    senioridade = enriched.seniority_signal or job.job_level
    if senioridade:
        props["Senioridade"] = {"select": {"name": senioridade}}

    if job.date_posted:
        props["Data da vaga"] = {"date": {"start": job.date_posted.isoformat()}}

    salary = _salary(enriched)
    if salary:
        props["Salário"] = _rich_text(salary)

    return props


def build_blocks(enriched: EnrichedJob) -> list[dict]:
    return _text_to_blocks(enriched.body_markdown)


def _create_page_with_retry(client: Client, **kwargs) -> dict:
    # Retry only ConnectError: the request never reached Notion (e.g. a DNS
    # blip), so retrying cannot create a duplicate page. Timeouts are not retried.
    try:
        return client.pages.create(**kwargs)
    except httpx.ConnectError as e:
        logger.warning("Notion connection failed (%s); retrying in %ss", e, _RETRY_DELAY_SECONDS)
        time.sleep(_RETRY_DELAY_SECONDS)
        return client.pages.create(**kwargs)


def push_job(
    client: Client, database_id: str, enriched: EnrichedJob, ai_min_score: float = 0.0
) -> None:
    blocks = build_blocks(enriched)
    page = _create_page_with_retry(
        client,
        parent={"database_id": database_id},
        properties=build_properties(enriched, ai_min_score),
        children=blocks[:_MAX_BLOCKS_PER_REQUEST],
    )
    remaining = blocks[_MAX_BLOCKS_PER_REQUEST:]
    while remaining:
        client.blocks.children.append(
            block_id=page["id"],
            children=remaining[:_MAX_BLOCKS_PER_REQUEST],
        )
        remaining = remaining[_MAX_BLOCKS_PER_REQUEST:]
