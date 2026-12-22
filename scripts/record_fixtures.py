"""Record one small real response per source for the tests.

Keeps the real shape and the first three jobs, and blanks free text and custom metadata,
which can name people.

    uv run python scripts/record_fixtures.py
"""

import json
from pathlib import Path
from typing import Any

import httpx

from reqtrail.ingest import user_agent
from reqtrail.sources import SOURCES

BOARDS = {"greenhouse": "stripe", "lever": "palantir", "ashby": "ramp"}
FREE_TEXT = ("description", "opening", "additional", "lists", "metadata", "salaryDescription")
OUT = Path(__file__).parent.parent / "tests" / "fixtures"


def redact(job: dict[str, Any]) -> dict[str, Any]:
    return {k: "[removed]" if k.startswith(FREE_TEXT) else v for k, v in job.items()}


for name, token in BOARDS.items():
    url = SOURCES[name].url.format(token=token)
    payload = httpx.get(url, headers={"User-Agent": user_agent()}, timeout=30).json()
    if isinstance(payload, list):
        payload = [redact(j) for j in payload[:3]]
    else:
        payload["jobs"] = [redact(j) for j in payload["jobs"][:3]]
    text = json.dumps(payload, indent=2, ensure_ascii=False) + "\n"
    (OUT / f"{name}.json").write_text(text, encoding="utf-8")
