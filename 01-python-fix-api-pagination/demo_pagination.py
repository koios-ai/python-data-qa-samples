"""Run the original and the fixed export against the offline fake API.

Usage: python demo_pagination.py NEW_OUTPUT_DIRECTORY
Writes before_orders.csv, after_orders.csv and summary.txt.
"""

import sys
from decimal import Decimal
from pathlib import Path
from typing import Any

from after import export_orders as after
from before import export_orders as before
from fake_orders_api import FakeOrdersAPI, load_orders


def eur(orders: list[dict[str, Any]]) -> Decimal:
    return sum((Decimal(order["total_eur"]) for order in orders), Decimal("0"))


def run(out_dir: Path) -> dict[str, Any]:
    """Run both versions, write the outputs and return the numbers."""
    if out_dir.exists() and any(out_dir.iterdir()):
        raise FileExistsError(f"{out_dir} is not empty; choose a new directory")
    out_dir.mkdir(parents=True, exist_ok=True)
    orders = load_orders()

    old_api = FakeOrdersAPI(orders)
    old_rows = before.fetch_orders(old_api)
    before.write_csv(old_rows, out_dir / "before_orders.csv")

    new_api = FakeOrdersAPI(orders)
    new_rows = after.fetch_orders(new_api)
    after.write_csv(new_rows, out_dir / "after_orders.csv")

    # Same export again, with one simulated HTTP 503 on the second request.
    flaky_api = FakeOrdersAPI(orders, fail_calls={2})
    retry_rows = after.fetch_orders(flaky_api, sleep=lambda seconds: None)

    exported = {row["order_id"] for row in old_rows}
    missing = [order for order in orders if order["order_id"] not in exported]
    numbers = {
        "api_orders": len(orders),
        "api_eur": eur(orders),
        "before_orders": len(old_rows),
        "before_eur": eur(old_rows),
        "before_requests": len(old_api.calls),
        "after_orders": len(new_rows),
        "after_eur": eur(new_rows),
        "after_requests": len(new_api.calls),
        "missing_orders": len(missing),
        "missing_eur": eur(missing),
        "missing_first": missing[0]["order_id"] if missing else "-",
        "missing_last": missing[-1]["order_id"] if missing else "-",
        "retry_orders": len(retry_rows),
        "retry_requests": len(flaky_api.calls),
    }
    summary = "\n".join([
        "Order export: original script vs fixed script (offline fake API,",
        "page size capped at 100, script requests 500 per page)",
        "",
        (f"Orders in the API:       {numbers['api_orders']:>4}   EUR {numbers['api_eur']:>10,.2f}"),
        (
            f"Original script CSV:     {numbers['before_orders']:>4}"
            f"   EUR {numbers['before_eur']:>10,.2f}"
            f"   ({numbers['before_requests']} API request)"
        ),
        (
            f"Fixed script CSV:        {numbers['after_orders']:>4}"
            f"   EUR {numbers['after_eur']:>10,.2f}"
            f"   ({numbers['after_requests']} API requests)"
        ),
        (
            f"Missing from original:   {numbers['missing_orders']:>4}"
            f"   EUR {numbers['missing_eur']:>10,.2f}"
            f"   ({numbers['missing_first']} to {numbers['missing_last']})"
        ),
        "",
        "Retry check: one simulated HTTP 503 on request 2.",
        (
            f"Fixed script retried and exported {numbers['retry_orders']} orders"
            f" in {numbers['retry_requests']} requests."
        ),
        "",
    ])
    (out_dir / "summary.txt").write_text(summary, encoding="utf-8", newline="\n")
    return numbers


def main(argv: list[str]) -> int:
    if len(argv) != 1:
        print(__doc__.strip(), file=sys.stderr)
        return 2
    out_dir = Path(argv[0])
    try:
        run(out_dir)
    except FileExistsError as exc:
        print(exc, file=sys.stderr)
        return 1
    print((out_dir / "summary.txt").read_text(encoding="utf-8"), end="")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
