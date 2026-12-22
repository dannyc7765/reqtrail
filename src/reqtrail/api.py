"""Read-only API over the published Parquet marts."""

import hashlib
import hmac
import json
import logging
import tempfile
import threading
import time
from collections import OrderedDict
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Annotated, Any, Literal

import duckdb
from fastapi import FastAPI, HTTPException, Query, Request, Response
from fastapi import Path as PathParam
from fastapi.responses import JSONResponse

from reqtrail import __version__
from reqtrail.storage import Store

log = logging.getLogger(__name__)
CACHE_CONTROL = "public, max-age=300, s-maxage=3600"


class MartsUnavailable(RuntimeError):
    pass


class Marts:
    """Keeps a verified local copy of the marts and checks for a new build now and then."""

    def __init__(self, store: Store, cache_dir: Path | None = None, ttl: float = 600) -> None:
        self._store = store
        self._cache = cache_dir or Path(tempfile.mkdtemp(prefix="reqtrail-"))
        self._ttl = ttl
        self._checked = float("-inf")
        self._lock = threading.Lock()
        self._con: duckdb.DuckDBPyConnection | None = None
        self.manifest: dict[str, Any] = {}

    def _refresh(self) -> None:
        blob = self._store.read("data/manifest.json")
        if blob is None:
            raise MartsUnavailable("no published build")
        manifest = json.loads(blob)
        if manifest == self.manifest:
            return
        con = duckdb.connect()
        for mart, meta in manifest["files"].items():
            data = self._store.read(f"data/{meta['file']}")
            if data is None or hashlib.sha256(data).hexdigest() != meta["sha256"]:
                raise MartsUnavailable(f"{mart} does not match the manifest")
            path = self._cache / f"{mart}.parquet"
            path.write_bytes(data)
            con.execute(f"create table {mart} as select * from read_parquet('{path.as_posix()}')")
            path.unlink()
        self._con, self.manifest = con, manifest

    def rows(self, sql: str, *params: Any) -> list[dict[str, Any]]:
        with self._lock:
            if time.monotonic() - self._checked > self._ttl:
                try:
                    self._refresh()
                    self._checked = time.monotonic()
                except Exception:
                    # A publish may be in progress: keep serving the previous build.
                    if self._con is None:
                        raise
                    log.exception("refresh failed, serving the previous build")
                    self._checked = time.monotonic() - self._ttl + 30
            if self._con is None:
                raise MartsUnavailable("no published build")
            cursor = self._con.cursor()
        result = cursor.execute(sql, list(params))
        names = [d[0] for d in result.description or []]
        return [dict(zip(names, row, strict=True)) for row in result.fetchall()]


class IpRateLimiter:
    """Token bucket per client address, in memory. API Gateway throttles the total."""

    def __init__(self, per_minute: int, max_clients: int = 10_000) -> None:
        self._rate = per_minute / 60
        self._burst = float(per_minute)
        self._max = max_clients
        self._buckets: OrderedDict[str, tuple[float, float]] = OrderedDict()
        self._lock = threading.Lock()

    def allow(self, client: str) -> bool:
        now = time.monotonic()
        with self._lock:
            tokens, last = self._buckets.pop(client, (self._burst, now))
            tokens = min(self._burst, tokens + (now - last) * self._rate)
            allowed = tokens >= 1
            self._buckets[client] = (tokens - 1 if allowed else tokens, now)
            if len(self._buckets) > self._max:
                self._buckets.popitem(last=False)
        return allowed


def client_address(request: Request, behind_cloudfront: bool) -> str:
    """CloudFront sends "ip:port" of the viewer; without CloudFront use the socket peer."""
    viewer = request.headers.get("cloudfront-viewer-address") if behind_cloudfront else None
    if viewer:
        return viewer.rsplit(":", 1)[0]
    return request.client.host if request.client else "unknown"


def create_app(
    marts: Marts, requests_per_minute: int = 60, origin_secret: str | None = None
) -> FastAPI:
    """With origin_secret, only answer requests that came through our CloudFront."""
    app = FastAPI(
        title="Reqtrail API",
        version=__version__,
        description="History of public company job boards: days open, reposts and closures.",
        docs_url="/api/docs",
        redoc_url=None,
        openapi_url="/api/openapi.json",
    )
    limiter = IpRateLimiter(requests_per_minute)

    @app.middleware("http")
    async def limit_and_cache(
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        is_api = request.url.path.startswith(("/companies", "/postings", "/api"))
        if origin_secret and not hmac.compare_digest(
            request.headers.get("x-origin-secret", "").encode(), origin_secret.encode()
        ):
            return JSONResponse({"detail": "Forbidden"}, status_code=403)
        if is_api and not limiter.allow(client_address(request, bool(origin_secret))):
            return JSONResponse(
                {"detail": "Too many requests"},
                status_code=429,
                headers={"Retry-After": "10", "Cache-Control": "no-store"},
            )
        response = await call_next(request)
        if is_api:
            ok = response.status_code == 200
            response.headers["Cache-Control"] = CACHE_CONTROL if ok else "no-store"
            response.headers["Access-Control-Allow-Origin"] = "*"
        return response

    @app.exception_handler(MartsUnavailable)
    async def unavailable(_: Request, exc: MartsUnavailable) -> JSONResponse:
        log.error("marts unavailable: %s", exc)
        return JSONResponse({"detail": "Data is not available yet"}, status_code=503)

    def meta() -> dict[str, Any]:
        keys = (
            "collection_start_date",
            "last_snapshot_date",
            "snapshot_days",
            "trends_available",
            "trends_expected_from",
        )
        return {k: marts.manifest.get(k) for k in keys}

    @app.get("/companies")
    def list_companies(
        q: Annotated[str | None, Query(max_length=100, description="Part of the name")] = None,
        sector: Literal["tech", "finance", "health"] | None = None,
        source: Literal["greenhouse", "lever", "ashby"] | None = None,
        limit: Annotated[int, Query(ge=1, le=500)] = 100,
        offset: Annotated[int, Query(ge=0, le=100_000)] = 0,
    ) -> dict[str, Any]:
        where = """where is_tracked
            and (?1::varchar is null or contains(lower(company_name), lower(?1)))
            and (?2::varchar is null or sector = ?2) and (?3::varchar is null or source = ?3)"""
        rows = marts.rows(
            f"""select *, count(*) over () as total from companies {where}
            order by lower(company_name), company_slug limit {limit} offset {offset}""",
            q,
            sector,
            source,
        )
        if rows:
            total = rows[0]["total"]
        else:
            total = marts.rows(f"select count(*) as n from companies {where}", q, sector, source)[
                0
            ]["n"]
        for row in rows:
            del row["total"]
        return {"meta": meta(), "total": total, "companies": rows}

    @app.get("/companies/{slug}")
    def get_company(
        slug: Annotated[str, PathParam(max_length=100)],
        limit: Annotated[int, Query(ge=1, le=1000, description="Open postings returned")] = 200,
        offset: Annotated[int, Query(ge=0, le=100_000)] = 0,
    ) -> dict[str, Any]:
        found = marts.rows("select * from companies where company_slug = ?", slug)
        if not found:
            raise HTTPException(404, "Unknown company")
        postings = marts.rows(
            f"""select * exclude (company_slug, is_open, closed_date) from postings
            where company_slug = ? and is_open
            order by days_since_published desc nulls last, posting_id
            limit {limit} offset {offset}""",
            slug,
        )
        events = marts.rows(
            """select e.* exclude (company_slug), p.title from posting_events as e
            join postings as p using (posting_id)
            where e.company_slug = ? and not e.is_baseline
            order by event_date desc, event_id limit 100""",
            slug,
        )
        trend = None
        if "company_daily" in marts.manifest.get("files", {}):
            trend = marts.rows(
                "select * exclude (company_slug) from company_daily"
                " where company_slug = ? order by snapshot_date",
                slug,
            )
        return {
            "meta": meta(),
            "company": found[0],
            "open_postings": postings,
            "recent_events": events,
            "trend": trend,
        }

    @app.get("/postings/{posting_id}/history")
    def get_posting_history(
        posting_id: Annotated[str, PathParam(max_length=300)],
    ) -> dict[str, Any]:
        found = marts.rows("select * from postings where posting_id = ?", posting_id)
        if not found:
            raise HTTPException(404, "Unknown posting")
        return {
            "meta": meta(),
            "posting": found[0],
            "versions": marts.rows(
                "select * exclude (posting_id, company_slug) from posting_history"
                " where posting_id = ? order by version_no",
                posting_id,
            ),
            "events": marts.rows(
                "select * exclude (posting_id, company_slug) from posting_events"
                " where posting_id = ? order by event_date, event_type desc",
                posting_id,
            ),
        }

    return app
