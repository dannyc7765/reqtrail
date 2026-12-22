"""The list of tracked companies."""

import csv
import re
from dataclasses import dataclass
from pathlib import Path

DEFAULT_PATH = Path(__file__).parent / "data" / "companies.csv"
SECTORS = {"tech", "finance", "health"}
_SLUG = re.compile(r"^[a-z0-9]+(-[a-z0-9]+)*$")
_TOKEN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")


@dataclass(frozen=True)
class Company:
    slug: str
    name: str
    sector: str
    source: str
    board_token: str


def load_companies(path: Path = DEFAULT_PATH) -> list[Company]:
    """Read and validate the seed. Slugs and tokens end up in URLs and file paths."""
    from reqtrail.sources import SOURCES

    with path.open(encoding="utf-8", newline="") as f:
        companies = [Company(**row) for row in csv.DictReader(f)]
    seen: set[str | tuple[str, str]] = set()
    for c in companies:
        if not _SLUG.match(c.slug) or not _TOKEN.match(c.board_token):
            raise ValueError(f"invalid slug or board token: {c}")
        if c.sector not in SECTORS or c.source not in SOURCES:
            raise ValueError(f"unknown sector or source: {c}")
        board = (c.source, c.board_token)
        if c.slug in seen or board in seen:
            raise ValueError(f"duplicate slug or board: {c}")
        seen |= {c.slug, board}
    return companies
