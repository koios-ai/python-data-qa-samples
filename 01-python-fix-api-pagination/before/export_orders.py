"""Export orders from the cursor-paginated orders API to a CSV file.

Original version, kept unchanged so the bug can be reproduced.

Usage:
    python export_orders.py --base-url http://127.0.0.1:8000 --out orders.csv

The API answers GET /orders?limit=N&cursor=C with
    {"orders": [...], "next_cursor": "<opaque string>" or null}
"""

import argparse
import csv
import json
import sys
import urllib.parse
import urllib.request
from collections.abc import Callable
from pathlib import Path
from typing import Any

COLUMNS = ["order_id", "created_at", "customer_id", "status", "total_eur"]
PAGE_SIZE = 500

Transport = Callable[[str | None, int], dict[str, Any]]


def http_transport(base_url: str, timeout: float = 30.0) -> Transport:
    """Return a transport that calls GET {base_url}/orders."""
    parsed = urllib.parse.urlparse(base_url)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        raise ValueError(f"unsupported base_url scheme or host: {base_url!r}")

    def fetch(cursor: str | None, limit: int) -> dict[str, Any]:
        query: dict[str, object] = {"limit": limit}
        if cursor is not None:
            query["cursor"] = cursor
        url = f"{base_url.rstrip('/')}/orders?{urllib.parse.urlencode(query)}"
        with urllib.request.urlopen(url, timeout=timeout) as response:  # nosec B310 # scheme validated as http/https above
            body = response.read()
        data: dict[str, Any] = json.loads(body)
        return data

    return fetch


def fetch_orders(transport: Transport, page_size: int = PAGE_SIZE) -> list[dict[str, Any]]:
    """Return every order from the API."""
    orders: list[dict[str, Any]] = []
    cursor: str | None = None
    while True:
        page = transport(cursor, page_size)
        orders.extend(page["orders"])
        # Fewer rows than we asked for means this was the last page.
        if len(page["orders"]) < page_size:
            break
        cursor = page["next_cursor"]
        if cursor is None:
            break
    return orders


def write_csv(orders: list[dict[str, Any]], path: Path) -> None:
    with open(path, "w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=COLUMNS, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(orders)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Export all orders to CSV.")
    parser.add_argument("--base-url", required=True)
    parser.add_argument("--out", required=True, type=Path)
    args = parser.parse_args(argv)
    orders = fetch_orders(http_transport(args.base_url))
    write_csv(orders, args.out)
    print(f"exported {len(orders)} orders to {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
