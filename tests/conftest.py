import json
from pathlib import Path
from typing import Any

import httpx

from reqtrail.companies import Company

FIXTURES = Path(__file__).parent / "fixtures"


async def no_sleep(_: float) -> None:
    return None


def fixture_payload(name: str) -> Any:
    return json.loads((FIXTURES / f"{name}.json").read_text(encoding="utf-8"))


def company(slug: str, source: str = "greenhouse") -> Company:
    return Company(slug, slug.title(), "tech", source, slug)


class FakeBoards:
    """Serves canned payloads by board token; an int is an HTTP error status."""

    def __init__(self, boards: dict[str, Any]) -> None:
        self.boards = boards
        self.requests: list[str] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        token = request.url.path.removesuffix("/jobs").rsplit("/", 1)[-1]
        self.requests.append(token)
        payload = self.boards[token]
        if isinstance(payload, list) and payload and isinstance(payload[0], httpx.Response):
            return payload.pop(0) if len(payload) > 1 else payload[0]
        if isinstance(payload, Exception):
            raise payload
        if isinstance(payload, int):
            return httpx.Response(payload)
        return httpx.Response(200, json=payload)

    def client(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(transport=httpx.MockTransport(self))
