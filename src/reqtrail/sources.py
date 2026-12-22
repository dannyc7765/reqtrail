"""The three job board APIs: how to call each one and which fields to keep.

Only the fields listed here are ever stored. Descriptions, custom metadata and application
questions are dropped before anything is written, because they can name recruiters or hold
contact details.
"""

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

Job = dict[str, Any]


class BadPayload(ValueError):
    """The board answered, but not with a job list we can trust."""


def _pick(raw: Any, fields: tuple[str, ...]) -> Job:
    if not isinstance(raw, dict):
        raise BadPayload(f"expected an object, got {type(raw).__name__}")
    return {k: raw[k] for k in fields if k in raw}


def _require(job: Job, *fields: str) -> None:
    for f in fields:
        if job.get(f) in (None, ""):
            raise BadPayload(f"job is missing {f!r}")


def _clean_url(job: Job, field: str) -> None:
    if not str(job.get(field, "")).startswith(("https://", "http://")):
        job[field] = None


def _job_list(raw: Any) -> list[Any]:
    if not isinstance(raw, list):
        raise BadPayload(f"expected a job list, got {type(raw).__name__}")
    return raw


def parse_greenhouse(payload: Any) -> list[Job]:
    jobs = []
    for raw in _job_list(payload.get("jobs") if isinstance(payload, dict) else payload):
        job = _pick(
            raw,
            (
                "id",
                "internal_job_id",
                "requisition_id",
                "title",
                "absolute_url",
                "first_published",
                "updated_at",
                "language",
            ),
        )
        _require(job, "id", "title")
        _clean_url(job, "absolute_url")
        job["location"] = _pick(raw.get("location") or {}, ("name",))
        jobs.append(job)
    return jobs


def parse_lever(payload: Any) -> list[Job]:
    jobs = []
    for raw in _job_list(payload):
        job = _pick(raw, ("id", "text", "createdAt", "country", "workplaceType", "hostedUrl"))
        _require(job, "id", "text")
        _clean_url(job, "hostedUrl")
        job["categories"] = _pick(
            raw.get("categories") or {},
            ("location", "allLocations", "commitment", "team", "department"),
        )
        jobs.append(job)
    return jobs


def parse_ashby(payload: Any) -> list[Job]:
    jobs = []
    for raw in _job_list(payload.get("jobs") if isinstance(payload, dict) else payload):
        job = _pick(
            raw,
            (
                "id",
                "title",
                "department",
                "team",
                "employmentType",
                "location",
                "isRemote",
                "isListed",
                "workplaceType",
                "publishedAt",
                "jobUrl",
            ),
        )
        _require(job, "id", "title")
        _clean_url(job, "jobUrl")
        jobs.append(job)
    return jobs


@dataclass(frozen=True)
class Source:
    name: str
    url: str
    # Minimum seconds between two request starts. Lever's robots.txt asks for 1 second;
    # the other two publish no number.
    min_interval: float
    parse: Callable[[Any], list[Job]]


SOURCES: dict[str, Source] = {
    s.name: s
    for s in (
        Source(
            "greenhouse",
            "https://boards-api.greenhouse.io/v1/boards/{token}/jobs",
            0.5,
            parse_greenhouse,
        ),
        Source("lever", "https://api.lever.co/v0/postings/{token}?mode=json", 1.0, parse_lever),
        Source("ashby", "https://api.ashbyhq.com/posting-api/job-board/{token}", 0.5, parse_ashby),
    )
}
