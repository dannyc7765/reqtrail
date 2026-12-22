import asyncio
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from conftest import FakeBoards, company, no_sleep
from fastapi.testclient import TestClient

from reqtrail import handlers
from reqtrail.api import IpRateLimiter, Marts, create_app
from reqtrail.companies import load_companies
from reqtrail.ingest import decode, encode, ingest
from reqtrail.storage import LocalStore
from reqtrail.transform import TransformError, check_freshness, transform


def test_api_without_a_build_answers_503(tmp_path: Path) -> None:
    api = TestClient(create_app(Marts(LocalStore(tmp_path))))
    response = api.get("/companies")
    assert response.status_code == 503
    assert response.headers["cache-control"] == "no-store"


def test_rate_limit_is_per_viewer_behind_cloudfront(tmp_path: Path) -> None:
    marts = Marts(LocalStore(tmp_path))
    api = TestClient(create_app(marts, requests_per_minute=2, origin_secret="s3cret"))

    def call(address: str, secret: str = "s3cret") -> int:
        headers = {"CloudFront-Viewer-Address": address, "X-Origin-Secret": secret}
        return api.get("/companies", headers=headers).status_code

    assert [call("198.51.100.1:4000") for _ in range(3)] == [503, 503, 429]
    assert call("2001:db8::1:4000") == 503
    assert call("203.0.113.9:1", secret="guess") == 403
    assert api.get("/companies").status_code == 403


def test_viewer_header_is_not_trusted_without_cloudfront(tmp_path: Path) -> None:
    api = TestClient(create_app(Marts(LocalStore(tmp_path)), requests_per_minute=1))
    codes = [
        api.get("/companies", headers={"CloudFront-Viewer-Address": f"192.0.2.{n}:1"}).status_code
        for n in range(2)
    ]
    assert codes == [503, 429]


def test_rate_limiter_forgets_old_clients() -> None:
    limiter = IpRateLimiter(1, max_clients=2)
    assert all(limiter.allow(c) for c in "abc")
    assert limiter.allow("a")


def test_bad_seed_rows_are_rejected(tmp_path: Path) -> None:
    seed = tmp_path / "companies.csv"
    header = "slug,name,sector,source,board_token\n"
    for row in (
        "../x,X,tech,lever,x",
        "x,X,tech,lever,a/b",
        "x,X,food,lever,x",
        "x,X,tech,z,x",
        "a,A,tech,lever,t\nb,B,tech,lever,t",
    ):
        seed.write_text(header + row + "\n")
        with pytest.raises(ValueError):
            load_companies(seed)


def test_lambda_handlers(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The deployed path: ingest and transform handlers, freshness check, API through Mangum."""
    raw, public = tmp_path / "raw-bucket", tmp_path / "public-bucket"
    monkeypatch.setenv("REQTRAIL_RAW_STORE", str(raw))
    monkeypatch.setenv("REQTRAIL_PUBLIC_STORE", str(public))
    monkeypatch.setenv("REQTRAIL_WORK_DIR", str(tmp_path / "work"))
    boards = FakeBoards({"acme": {"jobs": [{"id": 1, "title": "Engineer"}]}, "down": 404})
    monkeypatch.setattr(
        "reqtrail.companies.load_companies", lambda: [company(t) for t in boards.boards]
    )
    client = boards.client()
    monkeypatch.setattr("httpx.AsyncClient", lambda **_: client)
    monkeypatch.setattr("asyncio.sleep", no_sleep)

    summary = handlers.ingest_handler({}, None)
    assert (summary["ok"], summary["failed"]) == (1, 1)
    manifest = handlers.transform_handler({}, None)
    assert manifest["files"]["postings"]["rows"] == 1

    handlers._api.cache_clear()
    event = {
        "version": "2.0",
        "routeKey": "$default",
        "rawPath": "/companies/acme",
        "rawQueryString": "",
        "headers": {"host": "x.test"},
        "requestContext": {
            "http": {
                "method": "GET",
                "path": "/companies/acme",
                "protocol": "HTTP/1.1",
                "sourceIp": "192.0.2.1",
                "userAgent": "test",
            },
            "stage": "$default",
        },
        "isBase64Encoded": False,
    }
    response = handlers.api_handler(event, None)
    handlers._api.cache_clear()
    assert response["statusCode"] == 200
    assert '"open_postings":1' in response["body"]


def test_ingest_handler_raises_when_every_board_failed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("REQTRAIL_RAW_STORE", str(tmp_path))
    boards = FakeBoards({"down": 404})
    monkeypatch.setattr("reqtrail.companies.load_companies", lambda: [company("down")])
    client = boards.client()
    monkeypatch.setattr("httpx.AsyncClient", lambda **_: client)
    with pytest.raises(RuntimeError, match="every board failed"):
        handlers.ingest_handler({}, None)


def test_ingest_handler_raises_when_a_snapshot_was_not_stored(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The retry then stores only what is missing."""
    boards = FakeBoards({t: {"jobs": [{"id": 1, "title": "Engineer"}]} for t in ("a", "b")})
    broken = {"b"}

    class Flaky(LocalStore):
        def write(self, key: str, data: bytes, cache_control: str | None = None) -> None:
            if broken and key.endswith("/b.json.gz"):
                broken.clear()
                raise OSError("no answer")
            super().write(key, data, cache_control)

    monkeypatch.setenv("REQTRAIL_RAW_STORE", "unused")
    monkeypatch.setattr("reqtrail.handlers.open_store", lambda _: Flaky(tmp_path))
    monkeypatch.setattr("reqtrail.companies.load_companies", lambda: [company("a"), company("b")])
    clients = [boards.client(), boards.client()]
    monkeypatch.setattr("httpx.AsyncClient", lambda **_: clients.pop())
    with pytest.raises(RuntimeError, match="1 snapshots could not be stored"):
        handlers.ingest_handler({}, None)
    summary = handlers.ingest_handler({}, None)
    assert (summary["skipped"], summary["ok"]) == (1, 1)


def test_transform_publishes_then_alarms_when_a_source_is_mostly_down(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    raw, public = LocalStore(tmp_path / "raw-bucket"), LocalStore(tmp_path / "public-bucket")
    monkeypatch.setenv("REQTRAIL_RAW_STORE", str(raw.root))
    monkeypatch.setenv("REQTRAIL_PUBLIC_STORE", str(public.root))
    monkeypatch.setenv("REQTRAIL_WORK_DIR", str(tmp_path / "work"))
    boards = FakeBoards({"good": {"jobs": [{"id": 1, "title": "Engineer"}]}, "a": 403, "b": 403})
    companies = [company("good", "ashby"), company("a"), company("b")]
    asyncio.run(ingest(companies, raw, client=boards.client(), sleep=no_sleep))
    with pytest.raises(TransformError, match="greenhouse 2/2"):
        handlers.transform_handler({}, None)
    assert public.read("data/manifest.json")


def test_failed_snapshots_do_not_count_as_fresh(tmp_path: Path) -> None:
    store = LocalStore(tmp_path)
    old = datetime.now(UTC).date() - timedelta(days=5)
    good = FakeBoards({"acme": {"jobs": [{"id": 1, "title": "Engineer"}]}})
    asyncio.run(ingest([company("acme")], store, old, good.client(), no_sleep))
    key = store.keys("raw")[0]
    envelope = decode(store.read(key) or b"") | {"fetched_at": f"{old}T10:00:00+00:00"}
    store.write(key, encode(envelope))
    bad = FakeBoards({"acme": 500})
    asyncio.run(ingest([company("acme")], store, client=bad.client(), sleep=no_sleep))
    transform(tmp_path / "raw", tmp_path / "work", tmp_path / "public")
    with pytest.raises(TransformError, match="freshness"):
        check_freshness(tmp_path / "work")
