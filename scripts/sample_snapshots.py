"""Write three synthetic days ending today: python scripts/sample_snapshots.py STORE_FOLDER."""

import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

from reqtrail.ingest import encode, raw_key
from reqtrail.storage import LocalStore

store = LocalStore(Path(sys.argv[1]))
now = datetime.now(UTC)
OPEN = [[1, 2], [1], [1, 2]]  # posting 2 closes on day 2 and is reposted on day 3
for age, ids in zip((2, 1, 0), OPEN, strict=True):
    day = (now - timedelta(days=age)).date()
    jobs = [{"id": i, "title": f"Role {i}", "location": {"name": "New York"}} for i in ids]
    envelope = {
        "snapshot_date": day.isoformat(),
        "fetched_at": (now - timedelta(days=age)).isoformat(timespec="seconds"),
        "source": "greenhouse",
        "board_token": "acme",
        "company_slug": "acme",
        "company_name": "Acme",
        "sector": "tech",
        "status": "ok",
        "http_status": 200,
        "error": None,
        "job_count": len(jobs),
        "jobs": jobs,
    }
    store.write(raw_key(day, "greenhouse", "acme"), encode(envelope))
