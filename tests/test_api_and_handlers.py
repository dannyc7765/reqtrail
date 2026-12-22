from pathlib import Path

import pytest
from conftest import FakeBoards, company, no_sleep
from fastapi.testclient import TestClient

from reqtrail import handlers
from reqtrail.api import IpRateLimiter, Marts, create_app
from reqtrail.companies import load_companies
from reqtrail.storage import LocalStore


def test_api_without_a_build_answers_503(tmp_path: Path) -> None:
    api = TestClient(create_app(Marts(LocalStore(tmp_path))))
    response = api.get("/companies")
    assert response.status_code == 503
    assert response.headers["cache-control"] == "no-store"


def test_rate_limit_is_per_viewer(tmp_path: Path) -> None:
    api = TestClient(create_app(Marts(LocalStore(tmp_path)), requests_per_minute=2))
    one = {"CloudFront-Viewer-Address": "198.51.100.1:4000"}
    codes = [api.get("/companies", headers=one).status_code for _ in range(3)]
    assert codes == [503, 503, 429]
    other = {"CloudFront-Viewer-Address": "2001:db8::1:4000"}
    assert api.get("/companies", headers=other).status_code == 503


def test_rate_limiter_forgets_old_clients() -> None:
    limiter = IpRateLimiter(1, max_clients=2)
    assert all(limiter.allow(c) for c in "abc")
    assert limiter.allow("a")


def test_bad_seed_rows_are_rejected(tmp_path: Path) -> None:
    seed = tmp_path / "companies.csv"
    header = "slug,name,sector,source,board_token\n"
    for row in ("../x,X,tech,lever,x", "x,X,tech,lever,a/b", "x,X,food,lever,x", "x,X,tech,z,x"):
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
