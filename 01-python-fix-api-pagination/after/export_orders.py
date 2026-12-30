"""Export orders from the cursor-paginated orders API to a CSV file.

Fixed version: follows next_cursor to the end; see FIX_NOTES.md.

Usage:
    python export_orders.py --base-url http://127.0.0.1:8000 --out orders.csv

The API answers GET /orders?limit=N&cursor=C with
    {"orders": [...], "next_cursor": "<opaque string>" or null}
"""

import argparse
import csv
import json
import os
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable, Iterable
from pathlib import Path
from typing import Any

COLUMNS = ["order_id", "created_at", "customer_id", "status", "total_eur"]
PAGE_SIZE = 500
MAX_PAGES = 1000
RETRIES = 2
RETRY_STATUSES = {429, 500, 502, 503, 504}

Transport = Callable[[str | None, int], dict[str, Any]]


class ExportError(Exception):
    """The API answer cannot be trusted. Nothing is written."""


def http_transport(base_url: str, timeout: float = 30.0) -> Transport:
    """Return a transport that calls GET {base_url}/orders.

    Temporary failures surface as ConnectionError (HTTP 429, 500, 502, 503,
    504) or TimeoutError (connect or read timeout); fetch_orders retries both.
    """

    def fetch(cursor: str | None, limit: int) -> dict[str, Any]:
        query: dict[str, object] = {"limit": limit}
        if cursor is not None:
            query["cursor"] = cursor
        url = f"{base_url.rstrip('/')}/orders?{urllib.parse.urlencode(query)}"
        if urllib.parse.urlsplit(url).scheme not in {"http", "https"}:
            raise ValueError(f"unsupported URL scheme in {base_url!r}")
        try:
            with urllib.request.urlopen(url, timeout=timeout) as response:  # nosec B310 # scheme validated as http or https
                body = response.read()
        except urllib.error.HTTPError as exc:
            if exc.code in RETRY_STATUSES:
                raise ConnectionError(f"orders API answered HTTP {exc.code}") from exc
            raise
        except urllib.error.URLError as exc:
            # A connect timeout arrives wrapped in URLError; a read timeout
            # arrives as TimeoutError directly.
            if isinstance(exc.reason, TimeoutError):
                raise TimeoutError(f"orders API timed out: {exc.reason}") from exc
            raise
        try:
            page: dict[str, Any] = json.loads(body)
        except ValueError as exc:
            raise ExportError("orders API returned invalid JSON") from exc
        return page

    return fetch


def fetch_orders(
    transport: Transport,
    page_size: int = PAGE_SIZE,
    *,
    max_pages: int = MAX_PAGES,
    retries: int = RETRIES,
    sleep: Callable[[float], None] = time.sleep,
) -> list[dict[str, Any]]:
    """Return every order from the API, or raise. Never returns a partial list."""
    _check_int("page_size", page_size, 1)
    _check_int("max_pages", max_pages, 1)
    _check_int("retries", retries, 0)
    orders: list[dict[str, Any]] = []
    seen_cursors: set[str] = set()
    seen_ids: set[str] = set()
    cursor = None
    for _ in range(max_pages):
        page = _fetch_page(transport, cursor, page_size, retries, sleep)
        batch, next_cursor = _check_page(page)
        for order in batch:
            if order["order_id"] in seen_ids:
                raise ExportError(f"order {order['order_id']!r} returned twice")
            seen_ids.add(order["order_id"])
        orders.extend(batch)
        # The cursor, not the page length, says whether more pages exist.
        # The API may return fewer rows than requested on any page.
        if next_cursor is None:
            return orders
        if next_cursor in seen_cursors:
            raise ExportError(f"API repeated cursor {next_cursor!r}; stopping a loop")
        seen_cursors.add(next_cursor)
        cursor = next_cursor
    raise ExportError(f"not finished after {max_pages} pages; raise --max-pages if that is expected")


def _fetch_page(
    transport: Transport,
    cursor: str | None,
    page_size: int,
    retries: int,
    sleep: Callable[[float], None],
) -> object:
    attempt = 0
    while True:
        try:
            return transport(cursor, page_size)
        except (ConnectionError, TimeoutError):
            if attempt >= retries:
                raise
            sleep(0.5 * 2**attempt)
            attempt += 1


def _check_page(page: object) -> tuple[list[dict[str, Any]], str | None]:
    if not isinstance(page, dict) or not isinstance(page.get("orders"), list):
        raise ExportError("page has no 'orders' list")
    if "next_cursor" not in page:
        raise ExportError("page has no 'next_cursor' field")
    next_cursor = page["next_cursor"]
    if next_cursor is not None and (not isinstance(next_cursor, str) or not next_cursor.strip()):
        raise ExportError(f"invalid next_cursor {next_cursor!r}")
    for order in page["orders"]:
        if (
            not isinstance(order, dict)
            or not isinstance(order.get("order_id"), str)
            or any(column not in order for column in COLUMNS)
        ):
            raise ExportError(f"order without the expected fields: {order!r:.80}")
    return page["orders"], next_cursor


def _check_int(name: str, value: object, minimum: int) -> None:
    if type(value) is not int or value < minimum:
        raise ValueError(f"{name} must be an integer >= {minimum}")


def write_csv(orders: Iterable[dict[str, Any]], path: Path) -> None:
    """Write via a temp file in the same folder, then swap it in.

    A failed write leaves no partial CSV, and an existing file stays as it was.
    """
    path = Path(path)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp")
    try:
        with open(fd, "w", encoding="utf-8", newline="") as stream:
            writer = csv.DictWriter(stream, fieldnames=COLUMNS, extrasaction="ignore")
            writer.writeheader()
            writer.writerows(orders)
        mask = os.umask(0)
        os.umask(mask)
        os.chmod(tmp, 0o666 & ~mask)  # mkstemp makes 0600; restore normal mode
        os.replace(tmp, path)
    except BaseException:
        os.unlink(tmp)
        raise


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Export all orders to CSV.")
    parser.add_argument("--base-url", required=True)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--max-pages", type=int, default=MAX_PAGES)
    args = parser.parse_args(argv)
    try:
        orders = fetch_orders(http_transport(args.base_url), max_pages=args.max_pages)
        write_csv(orders, args.out)
    except (ExportError, OSError, ValueError) as exc:
        print(f"export failed, no CSV written: {exc}", file=sys.stderr)
        return 1
    print(f"exported {len(orders)} orders to {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
