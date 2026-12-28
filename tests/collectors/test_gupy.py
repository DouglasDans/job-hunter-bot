import logging
from datetime import UTC, datetime, timedelta
from unittest.mock import patch

import httpx

from src.collectors.gupy import _API_URL, _row_to_job, collect_gupy_jobs
from src.models import Profile


def _iso(dt: datetime) -> str:
    return dt.strftime("%Y-%m-%dT%H:%M:%S.000Z")


def make_profile(**kwargs) -> Profile:
    defaults = dict(
        keywords=["desenvolvedor java"],
        location="Brazil",
        stack_groups=[["Java"]],
        bonus_stack=[],
        seniority=[],
        modality=[],
        dealbreakers=[],
        hours_old=24,
    )
    defaults.update(kwargs)
    return Profile(**defaults)


def make_item(**kwargs) -> dict:
    defaults = dict(
        name="Desenvolvedor Java Pleno",
        careerPageName="Acme Corp",
        jobUrl="https://acme.gupy.io/job/1",
        description="Trabalhe com Java&nbsp;e Spring.",
        workplaceType="remote",
        city="",
        state="",
        country="Brasil",
        publishedDate=_iso(datetime.now(UTC) - timedelta(hours=1)),
    )
    defaults.update(kwargs)
    return defaults


def make_response(items: list[dict]) -> httpx.Response:
    return httpx.Response(
        200,
        json={"data": items, "pagination": {"total": len(items), "limit": 20, "offset": 0}},
        request=httpx.Request("GET", _API_URL),
    )


def test_row_to_job_maps_all_fields():
    job = _row_to_job(make_item(), None)
    assert job is not None
    assert job.title == "Desenvolvedor Java Pleno"
    assert job.company == "Acme Corp"
    assert job.url == "https://acme.gupy.io/job/1"
    assert job.source == "gupy"
    assert job.description == "Trabalhe com Java e Spring."
    assert job.is_remote is True
    assert job.job_level is None
    assert job.salary_min is None
    assert job.salary_max is None


def test_row_to_job_on_site_workplace_is_not_remote():
    assert _row_to_job(make_item(workplaceType="on-site"), None).is_remote is False


def test_row_to_job_hybrid_workplace_has_unknown_modality():
    assert _row_to_job(make_item(workplaceType="hybrid"), None).is_remote is None


def test_row_to_job_missing_workplace_has_unknown_modality():
    item = make_item()
    del item["workplaceType"]
    assert _row_to_job(item, None).is_remote is None


def test_collect_gupy_jobs_queries_portal_job_search_endpoint():
    profile = make_profile(keywords=["java"])
    with patch("src.collectors.gupy.httpx.get", return_value=make_response([])) as mock_get:
        collect_gupy_jobs(profile)

    assert mock_get.call_args.args[0] == "https://portal.gupy.io/api/job-search/jobs"
    assert mock_get.call_args.kwargs["params"]["jobName"] == "java"


def test_row_to_job_location_uses_city_state_when_present():
    job = _row_to_job(make_item(city="São Paulo", state="São Paulo", country="Brasil"), None)
    assert job.location == "São Paulo, São Paulo"


def test_row_to_job_location_falls_back_to_country_when_no_city():
    job = _row_to_job(make_item(city="", state="", country="Brasil"), None)
    assert job.location == "Brasil"


def test_row_to_job_missing_url_returns_none():
    assert _row_to_job(make_item(jobUrl=""), None) is None


def test_row_to_job_maps_published_at_to_date_posted():
    published_at = datetime(2026, 7, 21, 10, 0, tzinfo=UTC)
    job = _row_to_job(make_item(), published_at)
    assert job.date_posted == published_at.date()


def test_row_to_job_none_published_at_results_in_none_date_posted():
    job = _row_to_job(make_item(), None)
    assert job.date_posted is None


def test_collect_gupy_jobs_filters_by_hours_old():
    profile = make_profile(hours_old=24)
    recent = make_item(
        jobUrl="https://acme.gupy.io/job/recent",
        publishedDate=_iso(datetime.now(UTC) - timedelta(hours=1)),
    )
    old = make_item(
        jobUrl="https://acme.gupy.io/job/old",
        publishedDate=_iso(datetime.now(UTC) - timedelta(hours=48)),
    )
    with patch("src.collectors.gupy.httpx.get", return_value=make_response([recent, old])):
        jobs = collect_gupy_jobs(profile)

    urls = [j.url for j in jobs]
    assert urls == ["https://acme.gupy.io/job/recent"]


def test_collect_gupy_jobs_dedups_url_across_keywords():
    profile = make_profile(keywords=["java", "spring"])
    item = make_item(jobUrl="https://acme.gupy.io/job/1")
    with patch("src.collectors.gupy.httpx.get", return_value=make_response([item])) as mock_get:
        jobs = collect_gupy_jobs(profile)

    assert len(jobs) == 1
    assert mock_get.call_count == 2


def test_collect_gupy_jobs_continues_on_http_error(caplog):
    profile = make_profile(keywords=["java", "spring"])
    ok_item = make_item(jobUrl="https://acme.gupy.io/job/1")

    def side_effect(url, params, timeout):
        if params["jobName"] == "java":
            raise httpx.ConnectTimeout("boom")
        return make_response([ok_item])

    with (
        patch("src.collectors.gupy.httpx.get", side_effect=side_effect),
        caplog.at_level(logging.WARNING),
    ):
        jobs = collect_gupy_jobs(profile)

    assert len(jobs) == 1
    assert "java" in caplog.text


def test_collect_gupy_jobs_no_keywords_returns_empty():
    profile = make_profile(keywords=[])
    assert collect_gupy_jobs(profile) == []


def test_collect_gupy_jobs_date_only_published_date_within_window_is_kept():
    profile = make_profile(hours_old=48)
    today = datetime.now(UTC).date()
    item = make_item(
        jobUrl="https://acme.gupy.io/job/date-only",
        publishedDate=today.isoformat(),
    )
    with patch("src.collectors.gupy.httpx.get", return_value=make_response([item])):
        jobs = collect_gupy_jobs(profile)

    assert len(jobs) == 1
    assert jobs[0].date_posted == today


def test_collect_gupy_jobs_date_only_published_date_outside_window_is_discarded():
    profile = make_profile(hours_old=1)
    old_date = (datetime.now(UTC) - timedelta(days=5)).date()
    item = make_item(
        jobUrl="https://acme.gupy.io/job/old-date-only",
        publishedDate=old_date.isoformat(),
    )
    with patch("src.collectors.gupy.httpx.get", return_value=make_response([item])):
        jobs = collect_gupy_jobs(profile)

    assert jobs == []


def test_collect_gupy_jobs_malformed_published_date_logs_warning_and_keeps_job(caplog):
    profile = make_profile()
    item = make_item(
        jobUrl="https://acme.gupy.io/job/malformed",
        publishedDate="not-a-date",
    )
    with (
        patch("src.collectors.gupy.httpx.get", return_value=make_response([item])),
        caplog.at_level(logging.WARNING),
    ):
        jobs = collect_gupy_jobs(profile)

    assert len(jobs) == 1
    assert jobs[0].date_posted is None
    assert "not-a-date" in caplog.text


def test_collect_gupy_jobs_malformed_published_date_does_not_stop_processing_older_items():
    profile = make_profile(hours_old=1)
    malformed = make_item(
        jobUrl="https://acme.gupy.io/job/malformed",
        publishedDate="not-a-date",
    )
    old = make_item(
        jobUrl="https://acme.gupy.io/job/old",
        publishedDate=_iso(datetime.now(UTC) - timedelta(hours=48)),
    )
    with patch("src.collectors.gupy.httpx.get", return_value=make_response([malformed, old])):
        jobs = collect_gupy_jobs(profile)

    urls = [j.url for j in jobs]
    assert urls == ["https://acme.gupy.io/job/malformed"]


def _items(n: int, hours_ago: float, prefix: str) -> list[dict]:
    published = _iso(datetime.now(UTC) - timedelta(hours=hours_ago))
    return [
        make_item(jobUrl=f"https://acme.gupy.io/job/{prefix}-{i}", publishedDate=published)
        for i in range(n)
    ]


def test_collect_gupy_jobs_older_item_first_does_not_stop_collection():
    profile = make_profile(hours_old=24)
    items = _items(1, 48, "old") + _items(1, 1, "recent")
    with patch("src.collectors.gupy.httpx.get", return_value=make_response(items)):
        jobs = collect_gupy_jobs(profile)
    assert [j.url for j in jobs] == ["https://acme.gupy.io/job/recent-0"]


def test_collect_gupy_jobs_paginates_until_a_short_page():
    profile = make_profile(hours_old=24)
    pages = {0: _items(20, 1, "p1"), 20: _items(3, 1, "p2")}

    def side_effect(url, params, timeout):
        return make_response(pages.get(params["offset"], []))

    with patch("src.collectors.gupy.httpx.get", side_effect=side_effect) as mock_get:
        jobs = collect_gupy_jobs(profile)
    assert len(jobs) == 23
    assert mock_get.call_count == 2


def test_collect_gupy_jobs_stops_paginating_when_whole_page_is_older_than_cutoff():
    profile = make_profile(hours_old=24)
    with patch(
        "src.collectors.gupy.httpx.get", return_value=make_response(_items(20, 48, "old"))
    ) as mock_get:
        jobs = collect_gupy_jobs(profile)
    assert jobs == []
    assert mock_get.call_count == 1


def test_collect_gupy_jobs_invalid_json_skips_keyword_without_aborting(caplog):
    profile = make_profile(keywords=["java", "spring"])

    def side_effect(url, params, timeout):
        if params["jobName"] == "java":
            return httpx.Response(
                200, text="<html>blocked</html>", request=httpx.Request("GET", url)
            )
        return make_response(_items(1, 1, "ok"))

    with (
        patch("src.collectors.gupy.httpx.get", side_effect=side_effect),
        caplog.at_level(logging.WARNING),
    ):
        jobs = collect_gupy_jobs(profile)
    assert len(jobs) == 1
    assert "java" in caplog.text
