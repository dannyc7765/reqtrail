"""Recorded-response tests: real payloads from each API, trimmed by scripts/record_fixtures.py."""

import json

import pytest
from conftest import fixture_payload

from reqtrail.companies import load_companies
from reqtrail.sources import SOURCES, BadPayload

TITLE = {"greenhouse": "title", "lever": "text", "ashby": "title"}
URL = {"greenhouse": "absolute_url", "lever": "hostedUrl", "ashby": "jobUrl"}
PUBLISHED = {"greenhouse": "first_published", "lever": "createdAt", "ashby": "publishedAt"}


@pytest.mark.parametrize("name", SOURCES)
def test_recorded_response_is_parsed(name: str) -> None:
    jobs = SOURCES[name].parse(fixture_payload(name))
    assert len(jobs) == 3
    assert len({j["id"] for j in jobs}) == 3
    for job in jobs:
        assert job[TITLE[name]]
        assert job[URL[name]].startswith("https://")
        assert job[PUBLISHED[name]]


@pytest.mark.parametrize("name", SOURCES)
def test_free_text_and_metadata_are_never_kept(name: str) -> None:
    payload = fixture_payload(name)
    assert "[removed]" in json.dumps(payload)  # the recording had such fields
    kept = json.dumps(SOURCES[name].parse(payload))
    for word in ("[removed]", "description", "metadata", "additional", "questions"):
        assert word not in kept


@pytest.mark.parametrize("name", SOURCES)
@pytest.mark.parametrize("payload", [None, "oops", {}, {"jobs": None}, {"error": "x"}, 3])
def test_a_wrong_shape_is_an_error_not_an_empty_board(name: str, payload: object) -> None:
    with pytest.raises(BadPayload):
        SOURCES[name].parse(payload)


@pytest.mark.parametrize("name", SOURCES)
def test_job_without_id_is_rejected(name: str) -> None:
    payload = fixture_payload(name)
    jobs = payload if isinstance(payload, list) else payload["jobs"]
    del jobs[0]["id"]
    with pytest.raises(BadPayload):
        SOURCES[name].parse(payload)


def test_non_http_links_are_dropped() -> None:
    payload = {"jobs": [{"id": 1, "title": "x", "absolute_url": "javascript:alert(1)"}]}
    assert SOURCES["greenhouse"].parse(payload)[0]["absolute_url"] is None


def test_seed_is_valid() -> None:
    companies = load_companies()
    assert len(companies) == 200
    assert {c.sector for c in companies} == {"tech", "finance", "health"}
    assert len({(c.source, c.board_token) for c in companies}) == 200
