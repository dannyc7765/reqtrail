"""Take one snapshot of every board and store it as gzipped JSON, one file per board per day."""

import asyncio
import gzip
import json
import logging
import os
import random
import time
from collections import Counter
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime
from typing import Any

import httpx

from reqtrail import __version__
from reqtrail.companies import Company
from reqtrail.sources import SOURCES, BadPayload, Job, Source
from reqtrail.storage import Store

log = logging.getLogger(__name__)

MAX_ATTEMPTS = 4
MAX_RETRY_WAIT = 30.0
IN_FLIGHT_PER_SOURCE = 4
# Below the 15 minute Lambda limit: a source that hangs must not cost the others their day.
RUN_DEADLINE = 600.0
RETRYABLE = {408, 425, 429, 500, 502, 503, 504}

Sleep = Callable[[float], Awaitable[None]]


def user_agent() -> str:
    """Say what we are. REQTRAIL_CONTACT_URL adds a link where the bot is explained."""
    contact = os.environ.get("REQTRAIL_CONTACT_URL")
    note = f"+{contact}" if contact else "daily job-posting history snapshot; low rate"
    return f"reqtrail/{__version__} ({note})"


class RateLimiter:
    """Spaces request starts by a minimum interval and caps the number in flight."""

    def __init__(self, min_interval: float, sleep: Sleep = asyncio.sleep) -> None:
        self._interval = min_interval
        self._sleep = sleep
        self._next = 0.0
        self._lock = asyncio.Lock()
        self.slots = asyncio.Semaphore(IN_FLIGHT_PER_SOURCE)

    async def wait(self) -> None:
        async with self._lock:
            now = time.monotonic()
            delay = self._next - now
            self._next = max(now, self._next) + self._interval
            if delay > 0:
                await self._sleep(delay)


class BoardError(Exception):
    def __init__(self, message: str, http_status: int | None = None) -> None:
        super().__init__(message)
        self.http_status = http_status


def _retry_wait(attempt: int, response: httpx.Response | None) -> float:
    if response is not None:
        header = response.headers.get("Retry-After", "")
        if header.isdigit():
            return min(float(header), MAX_RETRY_WAIT)
    return min(2.0**attempt + random.random(), MAX_RETRY_WAIT)  # noqa: S311


async def fetch_board(
    client: httpx.AsyncClient,
    source: Source,
    token: str,
    limiter: RateLimiter,
    sleep: Sleep = asyncio.sleep,
) -> list[Job]:
    """Fetch and parse one board, retrying transient errors. Raises BoardError."""
    url = source.url.format(token=token)
    for attempt in range(1, MAX_ATTEMPTS + 1):
        response: httpx.Response | None = None
        try:
            async with limiter.slots:
                await limiter.wait()
                response = await client.get(url)
            if response.status_code == 200:
                return source.parse(response.json())
            error = BoardError(f"HTTP {response.status_code}", response.status_code)
            if response.status_code not in RETRYABLE:
                raise error
        except httpx.TransportError as e:
            error = BoardError(f"{type(e).__name__}")
        except (BadPayload, json.JSONDecodeError, UnicodeDecodeError) as e:
            raise BoardError(f"bad payload: {e}", 200) from e
        if attempt == MAX_ATTEMPTS:
            raise error
        await sleep(_retry_wait(attempt, response))
    raise AssertionError("unreachable")


def raw_key(day: date, source: str, token: str) -> str:
    return f"raw/date={day.isoformat()}/source={source}/{token}.json.gz"


def encode(envelope: dict[str, Any]) -> bytes:
    body = json.dumps(envelope, ensure_ascii=False, separators=(",", ":")).encode()
    return gzip.compress(body, mtime=0)


def decode(blob: bytes) -> dict[str, Any]:
    envelope: dict[str, Any] = json.loads(gzip.decompress(blob))
    return envelope


@dataclass(frozen=True)
class BoardResult:
    company: Company
    status: str  # ok | failed | skipped
    job_count: int
    error: str | None = None
    stored: bool = True


@dataclass(frozen=True)
class IngestSummary:
    snapshot_date: date
    results: list[BoardResult]

    def as_dict(self) -> dict[str, Any]:
        by_source: dict[str, Counter[str]] = {}
        for r in self.results:
            c = by_source.setdefault(r.company.source, Counter())
            c["boards"] += 1
            c[r.status] += 1
            c["postings"] += r.job_count
        return {
            "snapshot_date": self.snapshot_date.isoformat(),
            "boards": len(self.results),
            **{s: sum(r.status == s for r in self.results) for s in ("ok", "failed", "skipped")},
            "not_stored": sum(not r.stored for r in self.results),
            "postings": sum(r.job_count for r in self.results),
            "by_source": {k: dict(v) for k, v in sorted(by_source.items())},
            "failures": {r.company.slug: r.error for r in self.results if r.status == "failed"},
        }


async def _ingest_board(
    company: Company,
    day: date,
    store: Store,
    client: httpx.AsyncClient,
    limiter: RateLimiter,
    sleep: Sleep,
    deadline: float,
) -> BoardResult:
    key = raw_key(day, company.source, company.board_token)
    try:
        existing = await asyncio.to_thread(store.read, key)
        if existing is not None:
            previous = decode(existing)
            if previous["status"] == "ok":
                return BoardResult(company, "skipped", previous["job_count"])
    except (OSError, EOFError, ValueError, KeyError):
        log.warning("unreadable snapshot will be replaced: %s", key)

    jobs: list[Job] = []
    error: str | None = None
    http_status: int | None = 200
    try:
        async with asyncio.timeout_at(deadline):
            jobs = await fetch_board(
                client, SOURCES[company.source], company.board_token, limiter, sleep
            )
    except BoardError as e:
        error, http_status = str(e), e.http_status
    except TimeoutError:
        error, http_status = "run deadline reached", None
    except Exception as e:  # one bad board never fails the run
        log.exception("unexpected error for %s", company.slug)
        error, http_status = f"unexpected {type(e).__name__}", None

    status = "failed" if error else "ok"
    envelope = {
        "snapshot_date": day.isoformat(),
        "fetched_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "source": company.source,
        "board_token": company.board_token,
        "company_slug": company.slug,
        "company_name": company.name,
        "sector": company.sector,
        "status": status,
        "http_status": http_status,
        "error": error,
        "job_count": len(jobs),
        "jobs": jobs,
    }
    await asyncio.to_thread(store.write, key, encode(envelope))
    return BoardResult(company, status, len(jobs), error)


async def ingest(
    companies: Sequence[Company],
    store: Store,
    day: date | None = None,
    client: httpx.AsyncClient | None = None,
    sleep: Sleep = asyncio.sleep,
    max_seconds: float = RUN_DEADLINE,
) -> IngestSummary:
    """Snapshot every board. Pass day only in tests: boards show the present, not the past.

    Boards already stored for the day are not fetched again."""
    day = day or datetime.now(UTC).date()
    limiters = {name: RateLimiter(s.min_interval, sleep) for name, s in SOURCES.items()}
    deadline = asyncio.get_running_loop().time() + max_seconds
    own_client = client is None
    client = client or httpx.AsyncClient(
        headers={"User-Agent": user_agent()}, timeout=30, follow_redirects=True
    )
    try:
        outcomes = await asyncio.gather(
            *(
                _ingest_board(c, day, store, client, limiters[c.source], sleep, deadline)
                for c in companies
            ),
            return_exceptions=True,
        )
    finally:
        if own_client:
            await client.aclose()
    results = []
    for company, outcome in zip(companies, outcomes, strict=True):
        if isinstance(outcome, BoardResult):
            results.append(outcome)
        elif isinstance(outcome, Exception):  # e.g. the snapshot could not be stored
            log.error("could not store %s: %r", company.slug, outcome)
            results.append(
                BoardResult(company, "failed", 0, f"storage: {type(outcome).__name__}", False)
            )
        else:
            raise outcome
    return IngestSummary(day, results)
