"""AWS Lambda entry points. One container image, three commands."""

import asyncio
import json
import logging
import os
import shutil
from datetime import date
from functools import cache
from pathlib import Path
from typing import Any

from reqtrail.storage import download, open_store

logging.getLogger().setLevel(logging.INFO)
logging.getLogger("httpx").setLevel(logging.WARNING)
log = logging.getLogger(__name__)


def ingest_handler(event: dict[str, Any], context: object) -> dict[str, Any]:
    from reqtrail.companies import load_companies
    from reqtrail.ingest import ingest

    day = date.fromisoformat(event["date"]) if event.get("date") else None
    summary = asyncio.run(
        ingest(load_companies(), open_store(os.environ["REQTRAIL_RAW_STORE"]), day)
    ).as_dict()
    log.info(json.dumps(summary))
    if summary["ok"] + summary["skipped"] == 0:
        raise RuntimeError("every board failed")
    return summary


def transform_handler(event: dict[str, Any], context: object) -> dict[str, Any]:
    from reqtrail.transform import check_freshness, publish, transform

    work = Path(os.environ.get("REQTRAIL_WORK_DIR", "/tmp/reqtrail"))  # noqa: S108
    shutil.rmtree(work, ignore_errors=True)
    download(open_store(os.environ["REQTRAIL_RAW_STORE"]), "raw/", work)
    result = transform(work / "raw", work, work / "out")
    publish(result.out_dir, open_store(os.environ["REQTRAIL_PUBLIC_STORE"]))
    log.info(json.dumps(result.manifest))
    check_freshness(work)  # raises, and so alarms, when snapshots stopped arriving
    return result.manifest


@cache
def _api() -> Any:
    from mangum import Mangum

    from reqtrail.api import Marts, create_app

    marts = Marts(open_store(os.environ["REQTRAIL_PUBLIC_STORE"]))
    return Mangum(create_app(marts), lifespan="off")


def api_handler(event: dict[str, Any], context: Any) -> Any:
    return _api()(event, context)
