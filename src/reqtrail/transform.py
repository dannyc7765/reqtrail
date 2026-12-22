"""Raw snapshots -> DuckDB -> dbt -> Parquet marts, manifest and static site."""

import hashlib
import json
import logging
import os
import shutil
import subprocess
import sys
from collections.abc import Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import duckdb

from reqtrail.site import build_site
from reqtrail.storage import LocalStore, Store

log = logging.getLogger(__name__)

MARTS = {
    "companies": "company_slug",
    "postings": "company_slug, posting_id",
    "posting_history": "posting_id, version_no",
    "posting_events": "company_slug, event_date, posting_id, event_type, repost_kind",
    "company_daily": "company_slug, snapshot_date",
}
# A daily series is a trend, so it stays unpublished until this many days exist.
TREND_MARTS = {"company_daily"}
TREND_MIN_DAYS = 30

RAW_COLUMNS = {
    "snapshot_date": "DATE",
    "fetched_at": "TIMESTAMPTZ",
    "source": "VARCHAR",
    "board_token": "VARCHAR",
    "company_slug": "VARCHAR",
    "company_name": "VARCHAR",
    "sector": "VARCHAR",
    "status": "VARCHAR",
    "http_status": "INTEGER",
    "error": "VARCHAR",
    "job_count": "INTEGER",
    "jobs": "JSON[]",
}


class TransformError(RuntimeError):
    pass


@dataclass(frozen=True)
class TransformResult:
    out_dir: Path
    manifest: dict[str, Any]


def default_dbt_dir() -> Path:
    override = os.environ.get("REQTRAIL_DBT_DIR")
    return Path(override) if override else Path(__file__).resolve().parents[2] / "dbt"


def load_raw(raw_root: Path, db_path: Path) -> int:
    """Load every snapshot file into raw.board_snapshots of a fresh database."""
    if not any(raw_root.rglob("*.json.gz")):
        raise TransformError(f"no snapshots under {raw_root}; run `reqtrail ingest` first")
    db_path.parent.mkdir(parents=True, exist_ok=True)
    for stale in (db_path, Path(f"{db_path}.wal")):
        stale.unlink(missing_ok=True)
    columns = ", ".join(f"{name}: '{kind}'" for name, kind in RAW_COLUMNS.items())
    with duckdb.connect(str(db_path)) as con:
        con.execute(f"set memory_limit = '{os.environ.get('REQTRAIL_DUCKDB_MEMORY', '4GB')}'")
        # Each thread reserves a read buffer, so the thread count also bounds memory.
        con.execute(f"set threads = {int(os.environ.get('REQTRAIL_DBT_THREADS', '4'))}")
        con.execute("create schema raw")
        con.execute(
            f"""create table raw.board_snapshots as
            select * from read_json(?, columns = {{{columns}}}, format = 'unstructured',
                compression = 'gzip', maximum_object_size = 33554432, hive_partitioning = false)
            """,
            [(raw_root / "**" / "*.json.gz").as_posix()],
        )
        row = con.execute("select count(*) from raw.board_snapshots").fetchone()
    return int(row[0]) if row else 0


def run_dbt(command: Sequence[str], db_path: Path, dbt_dir: Path, work_dir: Path) -> None:
    env = os.environ | {
        "REQTRAIL_DUCKDB": db_path.as_posix(),
        "DBT_TARGET_PATH": str(work_dir / "dbt-target"),
        "DBT_LOG_PATH": str(work_dir / "dbt-logs"),
        "DBT_PROFILES_DIR": str(dbt_dir),
        "DBT_PROJECT_DIR": str(dbt_dir),
        "PYTHONUTF8": "1",
    }
    done = subprocess.run(
        [sys.executable, "-m", "reqtrail.dbt_runner", *command],
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    log.info(done.stdout)
    if done.returncode != 0:
        raise TransformError(
            f"dbt {command[0]} failed:\n{done.stdout[-6000:]}{done.stderr[-2000:]}"
        )


def _dataset_info(con: duckdb.DuckDBPyConnection) -> dict[str, Any]:
    row = con.execute(
        "select min(snapshot_date), max(snapshot_date), count(distinct snapshot_date)"
        " from stg_board_runs where status = 'ok'"
    ).fetchone()
    if row is None or row[0] is None:
        raise TransformError("no board has ever been fetched successfully")
    first, last, days = row
    return {
        "collection_start_date": first.isoformat(),
        "last_snapshot_date": last.isoformat(),
        "snapshot_days": days,
        "trends_available": days >= TREND_MIN_DAYS,
        "trend_min_days": TREND_MIN_DAYS,
        "trends_expected_from": None
        if days >= TREND_MIN_DAYS
        else (last + timedelta(days=TREND_MIN_DAYS - days)).isoformat(),
    }


def export_marts(db_path: Path, data_dir: Path) -> dict[str, Any]:
    """Write each mart as Parquet plus a manifest with row counts and checksums.

    The manifest points at copies whose path holds the checksum. They never change, so a reader
    always gets the bytes its manifest describes, even during a publish.
    """
    data_dir.mkdir(parents=True, exist_ok=True)
    shutil.rmtree(data_dir / "v", ignore_errors=True)
    with duckdb.connect(str(db_path), read_only=True) as con:
        info = _dataset_info(con)
        files = {}
        for mart, order in MARTS.items():
            path = data_dir / f"{mart}.parquet"
            path.unlink(missing_ok=True)
            if mart in TREND_MARTS and not info["trends_available"]:
                continue
            con.execute(
                f"copy (select * from {mart} order by {order})"
                f" to '{path.as_posix()}' (format parquet, compression zstd)"
            )
            row = con.execute(f"select count(*) from {mart}").fetchone()
            blob = path.read_bytes()
            digest = hashlib.sha256(blob).hexdigest()
            versioned = data_dir / "v" / digest[:16] / path.name
            versioned.parent.mkdir(parents=True)
            versioned.write_bytes(blob)
            files[mart] = {
                "file": versioned.relative_to(data_dir).as_posix(),
                "rows": row[0] if row else 0,
                "bytes": len(blob),
                "sha256": digest,
            }
    manifest = {
        "built_at": datetime.now(UTC).isoformat(timespec="seconds"),
        **info,
        "files": files,
    }
    (data_dir / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    return manifest


def transform(
    raw_root: Path, work_dir: Path, out_dir: Path, dbt_dir: Path | None = None
) -> TransformResult:
    """Build everything. Nothing is written to out_dir unless every dbt test passes."""
    dbt_dir = dbt_dir or default_dbt_dir()
    work_dir = work_dir.resolve()  # dbt changes directory, so relative paths would move
    db_path = work_dir / "reqtrail.duckdb"
    log.info("loaded %d snapshots", load_raw(raw_root, db_path))
    run_dbt(["build"], db_path, dbt_dir, work_dir)
    manifest = export_marts(db_path, out_dir / "data")
    build_site(out_dir / "data", out_dir)
    return TransformResult(out_dir, manifest)


def check_freshness(work_dir: Path, dbt_dir: Path | None = None) -> None:
    work_dir = work_dir.resolve()
    run_dbt(
        ["source", "freshness"],
        work_dir / "reqtrail.duckdb",
        dbt_dir or default_dbt_dir(),
        work_dir,
    )


def check_health(work_dir: Path) -> None:
    """Fail when most boards of one source failed in the latest snapshot."""
    with duckdb.connect(str(work_dir / "reqtrail.duckdb"), read_only=True) as con:
        bad = con.execute(
            """select source,
                count(*) filter (where status = 'failed') as failed, count(*) as boards
            from stg_board_runs
            where snapshot_date = (select max(snapshot_date) from stg_board_runs)
            group by source having failed > boards / 2 order by source"""
        ).fetchall()
    if bad:
        raise TransformError(
            "most boards failed: " + ", ".join(f"{s} {failed}/{n}" for s, failed, n in bad)
        )


def publish(out_dir: Path, store: Store) -> int:
    """Upload the site and marts, switch the manifest, then delete what nobody refers to.

    The files of the previous build stay for one more run, for readers with an old manifest.
    """
    previous = json.loads(store.read("data/manifest.json") or b"{}")
    in_use = {f"data/{f['file']}" for f in previous.get("files", {}).values()}
    local = LocalStore(out_dir)
    keys = [k for k in local.keys("") if k != "data/manifest.json"]

    def upload(key: str) -> None:
        store.write(key, (out_dir / key).read_bytes(), "public, max-age=300, s-maxage=3600")

    with ThreadPoolExecutor(16) as pool:
        list(pool.map(upload, keys))
    store.write("data/manifest.json", (out_dir / "data/manifest.json").read_bytes(), "no-cache")
    published = {*keys, "data/manifest.json"}
    keep = published | in_use
    for key in store.keys("c/") + store.keys("data/"):
        if key not in keep:
            store.delete(key)
    return len(published)
