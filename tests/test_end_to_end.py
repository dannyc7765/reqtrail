"""Three synthetic days through the real pipeline: ingest, dbt with its tests, marts, site, API.

Day 1  acme A B C D    lev L M    ash X Y(unlisted)    flaky F
Day 2  acme A' B  (C, D gone)     lev L (M gone)       ash X republished    flaky FAILS
Day 3  acme A' B C again, E = D under a new ID         lev L M2 (other city) ash X    flaky F
"""

import json
from datetime import date
from pathlib import Path
from typing import Any

import duckdb
import pytest
from conftest import FakeBoards, company, no_sleep
from fastapi.testclient import TestClient

from reqtrail.api import Marts, create_app
from reqtrail.ingest import ingest
from reqtrail.storage import LocalStore
from reqtrail.transform import publish, transform

D1, D2, D3 = date(2026, 1, 1), date(2026, 1, 2), date(2026, 1, 3)


def gh(id: int, title: str, city: str = "New York") -> dict[str, Any]:
    return {
        "id": id,
        "title": title,
        "location": {"name": city},
        "absolute_url": f"https://boards.test/{id}",
        "first_published": "2025-12-01T23:30:00-05:00",
    }


def lv(id: str, title: str, city: str) -> dict[str, Any]:
    return {
        "id": id,
        "text": title,
        "categories": {"location": city, "team": "Sales"},
        "hostedUrl": f"https://lever.test/{id}",
        "createdAt": 1764547200000,
    }


def ab(id: str, published: str, listed: bool = True) -> dict[str, Any]:
    return {
        "id": id,
        "title": "Analyst <script>",
        "location": "Remote",
        "publishedAt": published,
        "isListed": listed,
        "jobUrl": f"https://ashby.test/{id}",
    }


A, B, C, D = gh(1, "Engineer"), gh(2, "Designer"), gh(3, "Nurse"), gh(4, "Data  Analyst")
DAYS: dict[date, dict[str, Any]] = {
    D1: {
        "acme": {"jobs": [A, B, C, D]},
        "lev": [lv("l", "Seller", "Austin"), lv("m", "Manager", "Austin")],
        "ash": {"jobs": [ab("x", "2025-12-01T00:00:00Z"), ab("y", "2025-12-01T00:00:00Z", False)]},
        "flaky": {"jobs": [gh(9, "Clerk")]},
    },
    D2: {
        "acme": {"jobs": [gh(1, "Senior Engineer"), B]},
        "lev": [lv("l", "Seller", "Austin")],
        "ash": {"jobs": [ab("x", "2026-01-02T00:00:00Z")]},
        "flaky": 500,
    },
    D3: {
        "acme": {"jobs": [gh(1, "Senior Engineer"), B, C, gh(5, "Data Analyst")]},
        "lev": [lv("l", "Seller", "Austin"), lv("m2", "Manager", "Boston")],
        "ash": {"jobs": [ab("x", "2026-01-02T00:00:00Z")]},
        "flaky": {"jobs": [gh(9, "Clerk")]},
    },
}
COMPANIES = [
    company("acme"),
    company("lev", "lever"),
    company("ash", "ashby"),
    company("flaky"),
]


async def snapshot(root: Path, days: dict[date, dict[str, Any]]) -> None:
    for day, boards in days.items():
        async with FakeBoards(boards).client() as client:
            companies = [c for c in COMPANIES if c.slug in boards]
            await ingest(companies, LocalStore(root), day, client, no_sleep)


@pytest.fixture(scope="module")
def built(tmp_path_factory: pytest.TempPathFactory) -> Path:
    import asyncio

    root = tmp_path_factory.mktemp("e2e")
    asyncio.run(snapshot(root, DAYS))
    transform(root / "raw", root / "work", root / "public")
    return root / "public"


def query(public: Path, sql: str) -> list[tuple[Any, ...]]:
    with duckdb.connect() as con:
        for f in (public / "data").glob("*.parquet"):
            con.execute(f"create view {f.stem} as from read_parquet('{f.as_posix()}')")
        return con.execute(sql).fetchall()


def test_events_are_exactly_the_expected_ones(built: Path) -> None:
    events = query(
        built,
        """select split_part(posting_id, ':', 2) || ':' || split_part(posting_id, ':', 3),
                  event_date, event_type, coalesce(repost_kind, '')
           from posting_events where not is_baseline""",
    )
    assert sorted(events) == sorted(
        [
            ("acme:1", D2, "changed", ""),
            ("acme:3", D2, "closed", ""),
            ("acme:4", D2, "closed", ""),
            ("acme:3", D3, "reposted", "reopened"),
            ("acme:5", D3, "opened", ""),
            ("acme:5", D3, "reposted", "relisted"),
            ("lev:m", D2, "closed", ""),
            ("lev:m2", D3, "opened", ""),
            ("ash:x", D2, "reposted", "republished"),
        ]
    )


def test_relisted_posting_points_at_the_one_it_replaces(built: Path) -> None:
    sql = "select previous_posting_id from posting_events where repost_kind = 'relisted'"
    assert query(built, sql) == [("greenhouse:acme:4",)]


def test_failed_board_is_not_a_closure(built: Path) -> None:
    assert query(
        built,
        """select valid_from, valid_to, last_seen_date, is_current
           from posting_history where company_slug = 'flaky'""",
    ) == [(D1, None, D3, True)]


def test_history_is_type_2(built: Path) -> None:
    assert query(
        built,
        """select version_no, spell_no, title, valid_from, valid_to, is_current
           from posting_history where posting_id = 'greenhouse:acme:1' order by 1""",
    ) == [
        (1, 1, "Engineer", D1, D2, False),
        (2, 1, "Senior Engineer", D2, None, True),
    ]
    assert query(
        built,
        """select spell_no, valid_from, valid_to
           from posting_history where posting_id = 'greenhouse:acme:3' order by 1""",
    ) == [(1, D1, D2), (2, D3, None)]


def test_days_and_dates(built: Path) -> None:
    assert query(
        built,
        """select board_published_date, days_since_published, days_open_observed,
                  open_before_tracking
           from postings where posting_id = 'greenhouse:acme:2'""",
    ) == [(date(2025, 12, 2), 32, 2, True)]


def test_unlisted_ashby_jobs_are_left_out(built: Path) -> None:
    assert query(built, "select count(*) from postings where company_slug = 'ash'") == [(1,)]


def test_no_trend_before_thirty_days(built: Path) -> None:
    manifest = json.loads((built / "data/manifest.json").read_text())
    assert manifest["snapshot_days"] == 3
    assert manifest["trends_available"] is False
    assert manifest["trends_expected_from"] == "2026-01-30"
    assert "company_daily" not in manifest["files"]
    assert not (built / "data/company_daily.parquet").exists()


def test_site(built: Path) -> None:
    index = (built / "index.html").read_text(encoding="utf-8")
    assert "Trends appear after 30 days" in index
    assert index.count('<tr data-s="') == 4
    page = (built / "c/ash/index.html").read_text(encoding="utf-8")
    assert "Analyst &lt;script&gt;" in page
    assert "Analyst <script>" not in page


def test_publish_and_api(built: Path, tmp_path: Path) -> None:
    store = LocalStore(tmp_path)
    store.write("c/old-company/index.html", b"old")
    publish(built, store)
    assert store.read("c/old-company/index.html") is None

    api = TestClient(create_app(Marts(store, ttl=0)))
    listing = api.get("/companies", params={"q": "FLA", "sector": "tech"})
    assert [c["company_slug"] for c in listing.json()["companies"]] == ["flaky"]
    assert "s-maxage" in listing.headers["cache-control"]
    assert api.get("/companies", params={"offset": 50}).json()["total"] == 4

    acme = api.get("/companies/acme").json()
    assert acme["company"]["open_postings"] == 4
    assert acme["trend"] is None
    assert api.get("/companies/nope").status_code == 404

    history = api.get("/postings/greenhouse:acme:3/history").json()
    assert [e["event_type"] for e in history["events"]] == ["opened", "closed", "reposted"]
    assert len(history["versions"]) == 2
    assert api.get("/postings/nope/history").status_code == 404

    # A half-finished publish must not break readers.
    good = store.read("data/postings.parquet") or b""
    store.write("data/postings.parquet", b"half")
    manifest = json.loads(store.read("data/manifest.json") or b"{}")
    store.write("data/manifest.json", json.dumps(manifest | {"built_at": "later"}).encode())
    assert api.get("/companies/acme").status_code == 200
    store.write("data/postings.parquet", good)


async def test_relative_paths_stay_out_of_the_dbt_project(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    await snapshot(tmp_path, {D1: DAYS[D1]})
    monkeypatch.chdir(tmp_path)
    transform(Path("raw"), Path("work"), Path("public"))
    assert (tmp_path / "work/dbt-target/manifest.json").exists()


async def test_rules_that_need_more_days(tmp_path: Path) -> None:
    """One empty answer is ignored, two close the board; 30 days unlock trends; 90-day window."""
    from datetime import timedelta

    seller, other = gh(1, "Seller"), gh(7, "Other")
    days: dict[date, dict[str, Any]] = {}
    for n in range(30):
        day = D1 + timedelta(days=n)
        days[day] = {
            "acme": {"jobs": [] if n in (1, 3, 4) else [seller]},
            "flaky": {"jobs": [gh(9, "Clerk")] if n < 2 else [other]},
        }
    days[D3 + timedelta(days=90)] = {"flaky": {"jobs": [other, gh(10, "Clerk")]}}
    days[D3 + timedelta(days=91)] = {"flaky": {"jobs": [other, gh(10, "Clerk"), gh(11, "Clerk")]}}
    await snapshot(tmp_path, days)
    result = transform(tmp_path / "raw", tmp_path / "work", tmp_path / "public")
    assert result.manifest["trends_available"] is True
    acme = query(
        tmp_path / "public",
        """select event_date, event_type from posting_events
           where company_slug = 'acme' and not is_baseline order by 1""",
    )
    assert acme == [(date(2026, 1, 5), "closed"), (date(2026, 1, 6), "reposted")]
    # ID 10 opens exactly 90 days after the closure. ID 11 has no closure left to replace.
    relisted = query(
        tmp_path / "public",
        "select posting_id from posting_events where repost_kind = 'relisted'",
    )
    assert relisted == [("greenhouse:flaky:10",)]
    page = (tmp_path / "public/c/acme/index.html").read_text(encoding="utf-8")
    assert "Open postings by day" in page


def test_data_dictionary_lists_every_column(built: Path) -> None:
    readme = (Path(__file__).parents[1] / "README.md").read_text(encoding="utf-8")
    for mart in ("companies", "postings", "posting_history", "posting_events", "company_daily"):
        section = readme.split(f"\n### {mart}\n")[1].split("\n#")[0]
        rows = [line.split("|")[1] for line in section.splitlines() if line.startswith("| `")]
        documented = {name for row in rows for name in row.split("`")[1::2]}
        with duckdb.connect(str(built.parent / "work/reqtrail.duckdb"), read_only=True) as con:
            actual = {r[0] for r in con.execute(f"describe {mart}").fetchall()}
        assert documented == actual, mart
