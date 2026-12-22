"""Rules that need many days, checked in one run over a set of small boards."""

import asyncio
from collections.abc import Iterator
from datetime import date, timedelta
from pathlib import Path
from typing import Any

import duckdb
import pytest
from conftest import FakeBoards, no_sleep

from reqtrail.companies import Company
from reqtrail.ingest import ingest
from reqtrail.storage import LocalStore
from reqtrail.transform import transform

START = date(2026, 1, 1)
LAST = 93


def day(n: int) -> date:
    return START + timedelta(days=n)


def board(slug: str, token: str | None = None) -> Company:
    return Company(slug, slug.title(), "tech", "greenhouse", token or slug)


def jobs(*ids_and_titles: tuple[int, str]) -> dict[str, Any]:
    return {"jobs": [{"id": i, "title": t} for i, t in ids_and_titles]}


CLERK, OTHER = (9, "Clerk"), (7, "Other")


def boards_on(n: int) -> list[tuple[Company, Any]]:
    seen: list[tuple[Company, Any]] = []
    if n < 30:
        # One empty answer (day 1) is ignored; the second in a row (day 4) closes.
        seen.append((board("blink"), jobs() if n in (1, 3, 4) else jobs((1, "Seller"))))
        # Closes on day 2, comes back under new IDs 90 and 91 days later.
        seen.append((board("window"), jobs(CLERK) if n < 2 else jobs(OTHER)))
    if n == 92:
        seen.append((board("window"), jobs(OTHER, (10, "Clerk"))))
    if n == 93:
        seen.append((board("window"), jobs(OTHER, (10, "Clerk"), (11, "Clerk"))))
    if n == 92:
        # Dropped from the list one day before the end.
        seen.append((board("dropped"), jobs((1, "A"))))
    if n < 30 or n >= 92:
        # The first answer is empty, so the baseline is day 1.
        seen.append((board("late"), jobs() if n == 0 else jobs((1, "A"), (2, "B"))))
        # The company is renamed on day 5; the board stays the same.
        seen.append((board("old-name" if n < 5 else "new-name", "same"), jobs((1, "A"))))
        # The company moves to another board on day 3, with both read that day.
        if n <= 3:
            seen.append((board("mover", "before"), jobs((1, "A"), (2, "B"))))
        if n >= 3:
            seen.append((board("mover", "z-after"), jobs((5, "A"))))
    return seen


@pytest.fixture(scope="module")
def con(tmp_path_factory: pytest.TempPathFactory) -> Iterator[duckdb.DuckDBPyConnection]:
    root = tmp_path_factory.mktemp("rules")

    async def snapshots() -> None:
        for n in range(LAST + 1):
            for company, payload in boards_on(n):
                async with FakeBoards({company.board_token: payload}).client() as client:
                    await ingest([company], LocalStore(root), day(n), client, no_sleep)

    asyncio.run(snapshots())
    transform(root / "raw", root / "work", root / "public")
    with duckdb.connect(str(root / "work/reqtrail.duckdb"), read_only=True) as connection:
        connection.execute(f"set variable public = '{(root / 'public').as_posix()}'")
        yield connection


def events(con: duckdb.DuckDBPyConnection, slug: str) -> list[tuple[Any, ...]]:
    return con.execute(
        """select event_date, event_type, split_part(posting_id, ':', 3), repost_kind
        from posting_events where company_slug = ? and not is_baseline
        order by event_date, event_type, posting_id""",
        [slug],
    ).fetchall()


def public(con: duckdb.DuckDBPyConnection) -> Path:
    row = con.execute("select getvariable('public')").fetchone()
    assert row
    return Path(row[0])


def test_one_empty_answer_is_ignored_and_two_close(con: duckdb.DuckDBPyConnection) -> None:
    assert events(con, "blink") == [
        (day(4), "closed", "1", None),
        (day(5), "reposted", "1", "reopened"),
    ]


def test_relisting_window_is_90_days_and_each_closure_counts_once(
    con: duckdb.DuckDBPyConnection,
) -> None:
    assert events(con, "window") == [
        (day(2), "closed", "9", None),
        (day(2), "opened", "7", None),
        (day(92), "opened", "10", None),
        (day(92), "reposted", "10", "relisted"),
        (day(93), "opened", "11", None),
    ]


def test_empty_first_answer_does_not_use_up_the_baseline(con: duckdb.DuckDBPyConnection) -> None:
    assert events(con, "late") == []


def test_renamed_company_keeps_its_history(con: duckdb.DuckDBPyConnection) -> None:
    rows = con.execute(
        """select company_slug, first_seen_date, is_open from postings
        where posting_id = 'greenhouse:same:1'"""
    ).fetchall()
    assert rows == [("new-name", day(0), True)]
    assert events(con, "new-name") == []


def test_company_that_moves_boards(con: duckdb.DuckDBPyConnection) -> None:
    """The old board's postings become unknown: neither open nor closed."""
    rows = con.execute(
        "select posting_id, is_open from postings where company_slug = 'mover' order by 1"
    ).fetchall()
    assert rows == [
        ("greenhouse:before:1", None),
        ("greenhouse:before:2", None),
        ("greenhouse:z-after:5", True),
    ]
    company = """select board_token, open_postings, first_observed_date, observed_days
        from companies where company_slug = 'mover'"""
    assert con.execute(company).fetchall() == [("z-after", 1, day(0), 32)]
    assert events(con, "mover") == []


def test_company_no_longer_tracked(con: duckdb.DuckDBPyConnection) -> None:
    for slug in ("blink", "dropped"):
        row = "select is_tracked, open_postings from companies where company_slug = ?"
        assert con.execute(row, [slug]).fetchall() == [(False, None)]
        is_open = "select distinct is_open from postings where company_slug = ?"
        assert con.execute(is_open, [slug]).fetchall() == [(None,)]
    assert not (public(con) / "c/blink").exists()
    assert (public(con) / "c/late/index.html").exists()


def test_missing_publish_date_stays_unknown(con: duckdb.DuckDBPyConnection) -> None:
    sql = "select count(*), count(days_since_published) from postings where is_open"
    total, dated = con.execute(sql).fetchone() or (0, 0)
    assert total > 0
    assert dated == 0


def test_trends_unlock_after_thirty_days(con: duckdb.DuckDBPyConnection) -> None:
    assert (public(con) / "data/company_daily.parquet").exists()
    page = (public(con) / "c/late/index.html").read_text(encoding="utf-8")
    assert "Open postings by day" in page
