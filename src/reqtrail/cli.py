"""Command line: reqtrail up | ingest | transform | serve."""

import argparse
import asyncio
import json
import logging
import sys
from datetime import date
from pathlib import Path

from reqtrail.companies import DEFAULT_PATH, load_companies
from reqtrail.ingest import ingest
from reqtrail.storage import LocalStore
from reqtrail.transform import TransformError, check_freshness, transform


def _ingest(args: argparse.Namespace) -> int:
    companies = load_companies(args.companies)
    summary = asyncio.run(ingest(companies, LocalStore(args.data), args.date)).as_dict()
    print(json.dumps(summary, indent=2))
    return 0 if summary["ok"] + summary["skipped"] else 1


def _transform(args: argparse.Namespace) -> int:
    result = transform(args.data / "raw", args.data / "work", args.data / "public")
    print(json.dumps(result.manifest, indent=2))
    if args.freshness:
        check_freshness(args.data / "work")
    return 0


def _serve(args: argparse.Namespace) -> int:
    import uvicorn
    from fastapi.staticfiles import StaticFiles

    from reqtrail.api import Marts, create_app

    public = args.data / "public"
    if not (public / "index.html").exists():
        print("nothing to serve yet; run `reqtrail up` first", file=sys.stderr)
        return 1
    app = create_app(Marts(LocalStore(public)))
    app.mount("/", StaticFiles(directory=public, html=True))
    print(f"site and API: http://127.0.0.1:{args.port}")
    uvicorn.run(app, host="127.0.0.1", port=args.port, log_level="warning")
    return 0


def _up(args: argparse.Namespace) -> int:
    return _ingest(args) or _transform(args) or _serve(args)


def main() -> None:
    parser = argparse.ArgumentParser(prog="reqtrail", description=__doc__)
    parser.add_argument("--data", type=Path, default=Path("data"), help="data folder")
    commands = parser.add_subparsers(required=True)
    for name, run, text in (
        ("up", _up, "snapshot today, build everything and serve it locally"),
        ("ingest", _ingest, "snapshot every board once"),
        ("transform", _transform, "rebuild marts and site from all snapshots"),
        ("serve", _serve, "serve the site and API"),
    ):
        p = commands.add_parser(name, help=text)
        p.set_defaults(run=run)
        if name in ("up", "ingest"):
            p.add_argument("--companies", type=Path, default=DEFAULT_PATH)
            p.add_argument("--date", type=date.fromisoformat, help="snapshot date (default: today)")
        if name in ("up", "transform"):
            p.add_argument("--freshness", action="store_true", help="fail if data is stale")
        if name in ("up", "serve"):
            p.add_argument("--port", type=int, default=8000)
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    try:
        sys.exit(args.run(args))
    except TransformError as e:
        sys.exit(str(e))


if __name__ == "__main__":
    main()
