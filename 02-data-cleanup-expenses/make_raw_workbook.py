"""Generate the synthetic messy input workbook, reproducibly.

Usage:
    python make_raw_workbook.py data/expenses_raw.xlsx

All supplier names, notes and amounts are invented. A fixed random seed and
fixed file timestamps mean the same workbook content is produced on every run.
"""

from __future__ import annotations

import argparse
import random
from datetime import date, timedelta
from pathlib import Path
from typing import Any

from openpyxl import Workbook

from clean_expenses import RULES, deterministic_xlsx

SEED = 20260301
BASE_ENTRIES = 440

# (supplier, category, smallest amount, largest amount) in whole euros
SUPPLIERS = [
    ("Fernwald Bürobedarf GmbH", "Office Supplies", 4, 380),
    ("Bluefinch Cloud Ltd", "Software", 19, 950),
    ("Hollerbach Reisedienst", "Travel", 85, 1900),
    ("Nebelhorn Taxi & Transfer", "Travel", 14, 120),
    ("Quellstein Telekom AG", "Telecom", 29, 260),
    ("Moosgrund Hardware KG", "Hardware", 140, 3400),
    ("Silberkamm Seminare", "Training", 190, 2600),
    ("Tannwiese Catering", "Catering", 38, 940),
]
NOTES = [
    None,
    None,
    None,
    "Monthly plan",
    "Team lunch",
    "Client visit",
    "Licence renewal",
    "Replacement part",
    "Q2 offsite",
    "Workshop",
]


def messy_text(rng: random.Random, value: str) -> str:
    style = rng.random()
    if style < 0.55:
        return value
    if style < 0.68:
        return value.lower()
    if style < 0.78:
        return value.upper()
    if style < 0.90:
        return f" {value}  "
    return value.replace(" ", "\xa0", 1)  # non-breaking space from a copy-paste


def messy_id(rng: random.Random, entry_id: int) -> str | int:
    style = rng.random()
    if style < 0.70:
        return f"{entry_id:05d}"
    if style < 0.90:
        return entry_id  # typed into Excel as a number: leading zeros lost
    if style < 0.95:
        return f" {entry_id:05d} "
    return str(entry_id)


def messy_date(rng: random.Random, day: date) -> str | date:
    style = rng.random()
    if style < 0.40:
        return day  # a real Excel date cell
    if style < 0.75:
        return day.strftime("%d.%m.%Y")
    if style < 0.95:
        return day.isoformat()
    return f"{day.day}.{day.month}.{day.year} "


def messy_amount(rng: random.Random, cents: int) -> str | float:
    euros, rest = divmod(cents, 100)
    style = rng.random()
    if style < 0.45:
        return cents / 100  # a real number cell
    german = f"{euros:,}".replace(",", ".") + f",{rest:02d}"
    if style < 0.70:
        return german
    if style < 0.80:
        return f"{german} €"
    if style < 0.85:
        return f"EUR {german}"
    if style < 0.93:
        return f"{euros}.{rest:02d}"
    return f"{euros:,}.{rest:02d}"


def messy_category(rng: random.Random, category: str) -> str:
    if category == "Travel" and rng.random() < 0.12:
        return "Reisekosten"
    if category == "Office Supplies" and rng.random() < 0.12:
        return "Büromaterial"
    return messy_text(rng, category)


def base_entry(rng: random.Random, entry_id: int) -> dict[str, Any]:
    supplier, category, low, high = rng.choice(SUPPLIERS)
    return {
        "id": entry_id,
        "date": date(2026, 1, 1) + timedelta(days=rng.randrange(181)),
        "supplier": supplier,
        "category": category,
        "cents": rng.randrange(low * 100, high * 100),
        "note": rng.choice(NOTES),
    }


def render(rng: random.Random, entry: dict[str, Any]) -> list[Any]:
    return [
        messy_id(rng, entry["id"]),
        messy_date(rng, entry["date"]),
        messy_text(rng, entry["supplier"]),
        messy_category(rng, entry["category"]),
        messy_amount(rng, entry["cents"]),
        entry["note"],
    ]


def build_rows() -> list[list[Any] | None]:
    """Rendered data rows in sheet order; None marks a completely empty row."""
    rng = random.Random(SEED)  # nosec B311 # deterministic synthetic sample fixture
    ids = rng.sample(range(1, 9000), BASE_ENTRIES + 20)
    entries = [base_entry(rng, i) for i in ids[:BASE_ENTRIES]]
    spare = iter(ids[BASE_ENTRIES:])
    originals = [render(rng, e) for e in entries]
    rows: list[list[Any] | None] = [*originals]
    extras: list[list[Any] | None] = []

    # 18 duplicates: 10 pasted again unchanged, 8 typed again in another format.
    picked = rng.sample(range(BASE_ENTRIES), 22)
    for n, index in enumerate(picked[:18]):
        extras.append(list(originals[index]) if n < 10 else render(rng, entries[index]))

    # 3 IDs that appear twice with different content (all versions held).
    for index, change in zip(picked[18:21], ("cents", "date", "supplier"), strict=True):
        other = dict(entries[index])
        if change == "cents":
            other["cents"] += 1000
        elif change == "date":
            other["date"] += timedelta(days=1)
        else:
            names = [s[0] for s in SUPPLIERS if s[0] != other["supplier"]]
            other["supplier"] = rng.choice(names)
        extras.append(render(rng, other))

    # One ID whose second version has an impossible date (both versions held).
    broken = render(rng, entries[picked[21]])
    broken[1] = "30.02.2026"
    extras.append(broken)

    # Single rows with one value the rules must not guess.
    def bad(column: int, value: object) -> list[Any]:
        row = render(rng, base_entry(rng, next(spare)))
        row[column] = value
        return row

    extras += [
        bad(1, "31.04.2026"),
        bad(1, "03/04/2026"),
        bad(1, 46085),
        bad(4, "n/a"),
        bad(4, "1.250"),
        bad(4, 12.345),
        bad(3, "Misc"),
        bad(2, "Fernwald Burobedarf GmbH"),
        bad(0, "A-0417"),
        bad(0, None),
        bad(5, "=SUM(E2:E9)"),
    ]
    # Blank rows: 9 truly empty, 2 holding only a stray space.
    extras += [None] * 9 + [[None, " ", None, None, None, None]] * 2
    for row in extras:
        rows.insert(rng.randrange(1, len(rows)), row)
    return rows


def build_workbook() -> Workbook:
    workbook = Workbook()
    sheet = workbook.worksheets[0]
    sheet.title = RULES["sheet"]
    sheet.append(RULES["header"])
    for number, values in enumerate(build_rows(), 2):
        if values is None:
            continue  # leave the row empty
        for column, value in enumerate(values, 1):
            if value is None:
                continue
            cell = sheet.cell(number, column, value)
            if isinstance(value, str):
                cell.data_type = "s"
            elif isinstance(value, date):
                cell.number_format = "DD.MM.YYYY"
    workbook.properties.creator = "make_raw_workbook.py"
    return workbook


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("output", type=Path)
    args = parser.parse_args(argv)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_bytes(deterministic_xlsx(build_workbook()))
    print(f"Wrote {args.output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
