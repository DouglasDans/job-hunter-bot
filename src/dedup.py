import re
from urllib.parse import parse_qs, urlencode, urlparse, urlunparse

from notion_client import Client

from .models import Job


def normalize_url(url: str) -> str:
    parsed = urlparse(url)
    params = parse_qs(parsed.query)
    kept = {k: v[0] for k, v in params.items() if k == "jk"}
    return urlunparse(parsed._replace(query=urlencode(kept), fragment=""))


def normalize_company_title(company: str, title: str) -> str:
    def norm(value: str) -> str:
        return re.sub(r"\W+", " ", value.lower()).strip()

    company, title = norm(company), norm(title)
    if not company or not title:
        return ""
    return f"{company}|{title}"


def _plain_text(prop: dict, kind: str) -> str:
    return "".join(t.get("plain_text", "") for t in prop.get(kind, []))


def fetch_existing_index(client: Client, database_id: str) -> tuple[set[str], set[str]]:
    db = client.databases.retrieve(database_id=database_id)
    data_source_id = db["data_sources"][0]["id"]

    urls: set[str] = set()
    keys: set[str] = set()
    cursor = None
    while True:
        kwargs = {"start_cursor": cursor} if cursor else {}
        response = client.data_sources.query(data_source_id, **kwargs)
        for page in response.get("results", []):
            props = page.get("properties", {})
            raw = props.get("URL", {}).get("url") or ""
            if raw:
                urls.add(normalize_url(raw))
            key = normalize_company_title(
                _plain_text(props.get("Empresa", {}), "rich_text"),
                _plain_text(props.get("Nome", {}), "title"),
            )
            if key:
                keys.add(key)
        if not response.get("has_more"):
            break
        cursor = response.get("next_cursor")
    return urls, keys


def _same_company(a: str, b: str) -> bool:
    # "addvisor" and "addvisor group" are the same employer seen on two job boards.
    return a == b or a.startswith(b + " ") or b.startswith(a + " ")


def filter_new_jobs(
    jobs: list[Job],
    existing_urls: set[str],
    existing_keys: set[str] | None = None,
) -> list[Job]:
    seen_urls = set(existing_urls)
    companies_by_title: dict[str, set[str]] = {}
    for key in existing_keys or ():
        company, _, title = key.partition("|")
        companies_by_title.setdefault(title, set()).add(company)

    new_jobs: list[Job] = []
    for job in jobs:
        url = normalize_url(job.url)
        key = normalize_company_title(job.company, job.title)
        company, _, title = key.partition("|")
        if url in seen_urls:
            continue
        if key and any(_same_company(company, c) for c in companies_by_title.get(title, ())):
            continue
        seen_urls.add(url)
        if key:
            companies_by_title.setdefault(title, set()).add(company)
        new_jobs.append(job)
    return new_jobs
