"""Render the static site from the published Parquet marts."""

import json
import shutil
from pathlib import Path
from typing import Any

import duckdb
from jinja2 import Environment, PackageLoader, StrictUndefined

MAX_OPEN_ROWS = 200
MAX_EVENT_ROWS = 50


def _rows(con: duckdb.DuckDBPyConnection, sql: str, *params: Any) -> list[dict[str, Any]]:
    cur = con.execute(sql, list(params))
    names = [d[0] for d in cur.description or []]
    return [dict(zip(names, row, strict=True)) for row in cur.fetchall()]


def _group(rows: list[dict[str, Any]]) -> dict[str, list[dict[str, Any]]]:
    grouped: dict[str, list[dict[str, Any]]] = {}
    for row in rows:
        grouped.setdefault(row["company_slug"], []).append(row)
    return grouped


def build_site(data_dir: Path, out_dir: Path) -> int:
    """Write index.html and one page per company. Returns the number of company pages."""
    env = Environment(
        loader=PackageLoader("reqtrail"),
        autoescape=True,
        undefined=StrictUndefined,
        trim_blocks=True,
        lstrip_blocks=True,
    )
    env.filters["num"] = lambda v: "–" if v is None else f"{v:,.0f}"  # noqa: RUF001
    manifest = json.loads((data_dir / "manifest.json").read_text(encoding="utf-8"))
    with duckdb.connect() as con:
        for mart in manifest["files"]:
            path = (data_dir / f"{mart}.parquet").as_posix()
            con.execute(f"create view {mart} as select * from read_parquet('{path}')")
        companies = _rows(
            con, "select * from companies where is_tracked order by lower(company_name)"
        )
        open_postings = _group(
            _rows(
                con,
                """select * from postings where is_open
                qualify row_number() over (partition by company_slug
                    order by days_since_published desc nulls last, posting_id) <= ?
                order by company_slug, days_since_published desc nulls last, posting_id""",
                MAX_OPEN_ROWS,
            )
        )
        # The first day of a board is not news, so its "opened" events are not listed.
        events = _group(
            _rows(
                con,
                """select e.*, p.title, p.location, p.url
                from posting_events as e join postings as p using (posting_id, company_slug)
                where not e.is_baseline
                qualify row_number() over (partition by company_slug
                    order by event_date desc, event_id) <= ?
                order by company_slug, event_date desc, event_type, title""",
                MAX_EVENT_ROWS,
            )
        )
        daily = (
            _group(
                _rows(
                    con,
                    "select * from company_daily where is_observed"
                    " order by company_slug, snapshot_date",
                )
            )
            if "company_daily" in manifest["files"]
            else {}
        )
    shutil.rmtree(out_dir / "c", ignore_errors=True)
    out_dir.mkdir(parents=True, exist_ok=True)
    index = env.get_template("index.html").render(root="", m=manifest, companies=companies)
    (out_dir / "index.html").write_text(index, encoding="utf-8")
    (out_dir / "404.html").write_text(
        env.get_template("404.html").render(root="/", m=manifest), encoding="utf-8"
    )
    style = env.get_template("style.css").render()
    (out_dir / "style.css").write_text(style, encoding="utf-8")
    page = env.get_template("company.html")
    for c in companies:
        slug = c["company_slug"]
        folder = out_dir / "c" / slug
        folder.mkdir(parents=True)
        html = page.render(
            root="../../",
            m=manifest,
            c=c,
            open_postings=open_postings.get(slug, []),
            events=events.get(slug, []),
            daily=daily.get(slug, []),
        )
        (folder / "index.html").write_text(html, encoding="utf-8")
    return len(companies)
