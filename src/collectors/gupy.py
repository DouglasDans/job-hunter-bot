import html
import logging
from datetime import UTC, datetime, timedelta

import httpx

from ..models import Job, Profile

# Route used by the portal.gupy.io front end itself (not a documented public API);
# the old employability-portal.gupy.io/api/v1/jobs host started returning 404 in 2026.
_API_URL = "https://portal.gupy.io/api/job-search/jobs"

# Hybrid is left unknown (None) so the modality veto does not drop it.
_PAGE_SIZE = 20
# Pages per keyword; the loop stops earlier on a short page or one with no recent job.
_MAX_PAGES = 5

_WORKPLACE_TO_REMOTE = {"remote": True, "on-site": False}

logger = logging.getLogger(__name__)


def _parse_published_date(value: str) -> datetime | None:
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=UTC)
    return parsed


def _row_to_job(item: dict, published_at: datetime | None) -> Job | None:
    url = item.get("jobUrl") or ""
    if not url:
        return None

    city = item.get("city") or ""
    state = item.get("state") or ""
    location = f"{city}, {state}" if city else item.get("country") or ""

    return Job(
        title=item.get("name") or "",
        company=item.get("careerPageName") or "",
        url=url,
        source="gupy",
        description=html.unescape(item.get("description") or "").replace("\xa0", " "),
        location=location,
        is_remote=_WORKPLACE_TO_REMOTE.get(item.get("workplaceType") or ""),
        job_level=None,
        date_posted=published_at.date() if published_at else None,
        salary_min=None,
        salary_max=None,
    )


def _fetch_page(keyword: str, offset: int) -> list[dict] | None:
    try:
        response = httpx.get(
            _API_URL,
            params={"jobName": keyword, "limit": _PAGE_SIZE, "offset": offset},
            timeout=10,
        )
        response.raise_for_status()
        return response.json().get("data", [])
    except (httpx.HTTPError, ValueError) as e:
        # ValueError covers a 200 that is not JSON (e.g. a block page).
        logger.warning("Gupy collection failed for keyword %r (offset %d): %s", keyword, offset, e)
        return None


def collect_gupy_jobs(profile: Profile) -> list[Job]:
    if not profile.keywords:
        return []

    cutoff = datetime.now(UTC) - timedelta(hours=profile.hours_old)
    seen: set[str] = set()
    jobs: list[Job] = []

    for keyword in profile.keywords:
        for page in range(_MAX_PAGES):
            items = _fetch_page(keyword, offset=page * _PAGE_SIZE)
            if items is None:
                break
            page_has_recent = False
            for item in items:
                published = item.get("publishedDate")
                published_at = _parse_published_date(published) if published else None
                if published and published_at is None:
                    logger.warning(
                        "Gupy: could not parse publishedDate %r for job %r (keyword %r)",
                        published,
                        item.get("jobUrl"),
                        keyword,
                    )
                if published_at is not None and published_at < cutoff:
                    continue  # skip, do not stop: the API order is not a documented contract
                page_has_recent = True

                job = _row_to_job(item, published_at)
                if job is None or job.url in seen:
                    continue
                seen.add(job.url)
                jobs.append(job)

            if len(items) < _PAGE_SIZE or not page_has_recent:
                break

    return jobs
