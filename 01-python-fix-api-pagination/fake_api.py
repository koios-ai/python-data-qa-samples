"""Offline stand-in for the orders API, used by the tests and the demo.

No network: the fake is a plain callable with the same contract as the
script's HTTP transport, transport(cursor, limit) -> page dict.
"""

import base64
import json
from collections.abc import Iterable
from pathlib import Path
from typing import Any

FIXTURE = Path(__file__).parent / "fixtures" / "orders.json"


def load_orders(path: Path = FIXTURE) -> list[dict[str, Any]]:
    orders: list[dict[str, Any]] = json.loads(path.read_text(encoding="utf-8"))
    return orders


class FakeOrdersAPI:
    """Serve orders like GET /orders: at most max_page_size per page.

    Like many real APIs, it caps the page size silently: asking for 500 rows
    returns 100. fail_calls lists 1-based call numbers that raise
    ConnectionError, the way the HTTP transport reports an HTTP 503.
    """

    def __init__(
        self,
        orders: Iterable[dict[str, Any]],
        *,
        max_page_size: int = 100,
        fail_calls: Iterable[int] = (),
    ) -> None:
        self.orders = list(orders)
        self.max_page_size = max_page_size
        self.fail_calls = set(fail_calls)
        self.calls: list[tuple[str | None, int]] = []

    def __call__(self, cursor: str | None, limit: int) -> dict[str, Any]:
        self.calls.append((cursor, limit))
        if len(self.calls) in self.fail_calls:
            raise ConnectionError("simulated HTTP 503 from orders API")
        start = 0 if cursor is None else _decode(cursor)
        end = start + min(limit, self.max_page_size)
        next_cursor = _encode(end) if end < len(self.orders) else None
        page = [dict(order) for order in self.orders[start:end]]
        return {"orders": page, "next_cursor": next_cursor}


def _encode(offset: int) -> str:
    return base64.urlsafe_b64encode(f"offset={offset}".encode()).decode()


def _decode(cursor: str) -> int:
    text = base64.urlsafe_b64decode(cursor.encode()).decode()
    if not text.startswith("offset="):
        raise ValueError(f"unknown cursor {cursor!r}")
    return int(text.removeprefix("offset="))
