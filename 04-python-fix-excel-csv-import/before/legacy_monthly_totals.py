"""Print and save monthly totals per category from an Excel CSV export.

Original version (the buggy script from the brief). It works on the developer's
US test file and fails on files saved by German/European Excel.

Usage: python monthly_totals.py expenses.csv [--out totals.csv]
"""

import argparse
import csv
import re
from collections import defaultdict
from os import PathLike


def parse_date(text: str) -> str:
    """Return 'YYYY-MM' for 2026-04-03 or Excel's 4/3/2026 (4.3.2026 works too)."""
    text = text.strip()
    if "-" in text:
        year, month, _day = text.split("-")
    else:
        month, _day, year = re.split(r"[/.]", text)
    return f"{int(year)}-{int(month):02d}"


def monthly_totals(path: str | PathLike[str]) -> dict[tuple[str, str], float]:
    totals: defaultdict[tuple[str, str], float] = defaultdict(float)
    with open(path, newline="", encoding="utf-8") as f:
        for row in csv.DictReader(f):
            try:
                amount = float(row["amount"])
            except ValueError:
                continue  # skip blank or junk lines
            month = parse_date(row["date"])
            totals[(month, row["category"])] += amount
    return dict(totals)


def print_report(totals: dict[tuple[str, str], float]) -> None:
    print(f"{'month':<8} {'category':<20} {'total':>10}")
    for (month, category), total in sorted(totals.items()):
        print(f"{month:<8} {category:<20} {total:>10.2f}")
    print(f"{'TOTAL':<29} {sum(totals.values()):>10.2f}")


def write_csv(path: str | PathLike[str], totals: dict[tuple[str, str], float]) -> None:
    with open(path, "w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow(["month", "category", "total"])
        for (month, category), total in sorted(totals.items()):
            writer.writerow([month, category, f"{total:.2f}"])


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("csv_file")
    parser.add_argument("--out")
    args = parser.parse_args()
    totals = monthly_totals(args.csv_file)
    print_report(totals)
    if args.out:
        write_csv(args.out, totals)


if __name__ == "__main__":
    main()
