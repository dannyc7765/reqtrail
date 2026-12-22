import asyncio
from datetime import date
from pathlib import Path

import httpx
import pytest
from conftest import FakeBoards, company, no_sleep

from reqtrail.ingest import RateLimiter, decode, ingest, raw_key, user_agent
from reqtrail.storage import LocalStore

DAY = date(2026, 1, 1)
JOB = {"id": 1, "title": "Engineer", "absolute_url": "https://x.test/1", "location": {"name": "NY"}}
OK = {"jobs": [JOB]}


async def run(store: LocalStore, boards: FakeBoards, day: date = DAY):  # type: ignore[no-untyped-def]
    companies = [company(t) for t in boards.boards]
    async with boards.client() as client:
        return await ingest(companies, store, day, client, no_sleep)


async def test_one_bad_board_never_fails_the_run(tmp_path: Path) -> None:
    boards = FakeBoards(
        {
            "good": OK,
            "gone": 404,
            "down": 503,
            "garbage": {"jobs": "nope"},
            "offline": httpx.ConnectError("no route"),
            "weird": RuntimeError("bug"),
        }
    )
    store = LocalStore(tmp_path)
    summary = (await run(store, boards)).as_dict()
    assert (summary["ok"], summary["failed"]) == (1, 5)
    assert summary["failures"]["down"] == "HTTP 503"
    assert boards.requests.count("down") == 4  # retried
    assert boards.requests.count("gone") == 1  # not retried
    failed = decode(store.read(raw_key(DAY, "greenhouse", "down")) or b"")
    assert failed["status"] == "failed"
    assert failed["jobs"] == []


async def test_transient_error_is_retried(tmp_path: Path) -> None:
    boards = FakeBoards(
        {"a": [httpx.Response(429, headers={"Retry-After": "1"}), httpx.Response(200, json=OK)]}
    )
    assert (await run(LocalStore(tmp_path), boards)).as_dict()["ok"] == 1


async def test_rerun_same_day_is_idempotent_and_only_retries_failures(tmp_path: Path) -> None:
    store = LocalStore(tmp_path)
    await run(store, FakeBoards({"a": OK, "b": 500}))
    before = {k: store.read(k) for k in store.keys("raw")}

    again = FakeBoards({"a": {"jobs": []}, "b": OK})
    summary = (await run(store, again)).as_dict()
    assert again.requests == ["b"]
    assert (summary["skipped"], summary["ok"], summary["postings"]) == (1, 1, 2)
    key = raw_key(DAY, "greenhouse", "a")
    assert store.read(key) == before[key]
    assert store.keys("raw") == sorted(before)


async def test_storage_layout(tmp_path: Path) -> None:
    store = LocalStore(tmp_path)
    await run(store, FakeBoards({"a": OK}))
    assert store.keys("raw") == ["raw/date=2026-01-01/source=greenhouse/a.json.gz"]


async def test_storage_failure_is_contained(tmp_path: Path) -> None:
    class Flaky(LocalStore):
        def write(self, key: str, data: bytes, cache_control: str | None = None) -> None:
            if key.endswith("/b.json.gz"):
                raise OSError("disk full")
            super().write(key, data, cache_control)

    summary = (await run(Flaky(tmp_path), FakeBoards({"a": OK, "b": OK}))).as_dict()
    assert (summary["ok"], summary["failed"]) == (1, 1)


async def test_rate_limiter_spaces_requests() -> None:
    waits: list[float] = []

    async def record(seconds: float) -> None:
        waits.append(seconds)

    limiter = RateLimiter(1.0, record)
    for _ in range(3):
        await limiter.wait()
    assert waits == [pytest.approx(1, abs=0.1), pytest.approx(2, abs=0.1)]


def test_user_agent_names_the_bot(monkeypatch: pytest.MonkeyPatch) -> None:
    assert user_agent().startswith("reqtrail/")
    monkeypatch.setenv("REQTRAIL_CONTACT_URL", "https://example.test")
    assert "+https://example.test" in user_agent()


async def test_a_hanging_source_does_not_cost_the_others_their_day(tmp_path: Path) -> None:
    async def answer(request: httpx.Request) -> httpx.Response:
        if "/hang/" in request.url.path:
            await asyncio.sleep(60)
        return httpx.Response(200, json=OK)

    async with httpx.AsyncClient(transport=httpx.MockTransport(answer)) as client:
        summary = await ingest(
            [company("hang"), company("good")],
            LocalStore(tmp_path),
            DAY,
            client,
            no_sleep,
            max_seconds=0.5,
        )
    assert summary.as_dict()["failures"] == {"hang": "run deadline reached"}
    assert summary.as_dict()["ok"] == 1
