"""Clean a messy monthly expense workbook with explicit, agreed rules.

Usage:
    python clean_expenses.py data/expenses_raw.xlsx sample_output

The input workbook is only read, never written. Every source row ends up in
exactly one place: the clean sheet, the review sheet, or the change log (as a
removed duplicate or a skipped blank row). Totals are summed in whole cents.
"""

from __future__ import annotations

import argparse
import csv
import difflib
import hashlib
import io
import re
import zipfile
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any, TypedDict

from openpyxl import Workbook, load_workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.worksheet import Worksheet


# --------------------------------------------------------------------------
# Agreed rules. This block is the only place to change for another dataset.
# --------------------------------------------------------------------------
class Rules(TypedDict):
    sheet: str
    header: list[str]
    max_rows: int
    id_digits: int
    date_formats: list[str]
    currency_marks: list[str]
    categories: list[str]
    category_aliases: dict[str, str]
    suppliers: list[str]


RULES: Rules = {
    "sheet": "Expenses",
    "header": ["Entry ID", "Date", "Supplier", "Category", "Amount (EUR)", "Note"],
    "max_rows": 20_000,
    "id_digits": 5,
    "date_formats": [  # ISO 2026-03-05 and German 05.03.2026 (day first)
        r"(?P<y>\d{4})-(?P<m>\d{2})-(?P<d>\d{2})",
        r"(?P<d>\d{1,2})\.(?P<m>\d{1,2})\.(?P<y>\d{4})",
    ],
    "currency_marks": ["€", "EUR"],
    "categories": [
        "Catering",
        "Hardware",
        "Office Supplies",
        "Software",
        "Telecom",
        "Training",
        "Travel",
    ],
    "category_aliases": {"reisekosten": "Travel", "büromaterial": "Office Supplies"},
    "suppliers": [
        "Bluefinch Cloud Ltd",
        "Fernwald Bürobedarf GmbH",
        "Hollerbach Reisedienst",
        "Moosgrund Hardware KG",
        "Nebelhorn Taxi & Transfer",
        "Quellstein Telekom AG",
        "Silberkamm Seminare",
        "Tannwiese Catering",
    ],
}

RULE_TEXT = {
    "R1": "Text: spaces trimmed and collapsed; text Excel would run as a formula is held",
    "R2": "Fully blank rows are skipped",
    "R3": "Entry ID: 1 to 5 digits, padded with leading zeros, stored as text",
    "R4": "Date: ISO (2026-03-05), German (05.03.2026) or a real Excel date",
    "R5": "Amount: decimal comma or point, thousands marks and €/EUR removed, max 2 decimals",
    "R6": "Category: matched to the agreed list, case-insensitive, two German aliases",
    "R7": "Supplier: matched to the supplier list, case-insensitive, no fuzzy matching",
    "R8": "Duplicates: identical rows removed; same ID with different content held",
}

FIELDS = ("entry_id", "date", "supplier", "category", "amount", "note")
OUTPUT_NAMES = ("expenses_clean.xlsx", "expenses_clean.csv", "REPORT.md")
FIXED_TIMESTAMP = (2026, 1, 1, 0, 0, 0)
# Leading characters that make Excel (or a CSV opened in Excel) run a formula.
FORMULA_STARTS = ("=", "+", "-", "@", "\t", "\r")
REASON_LABELS = {
    "amount_ambiguous": "amount could be read two ways",
    "amount_not_a_number": "amount is not a number",
    "amount_too_many_decimals": "amount has more than 2 decimals",
    "conflicting_id": "same entry ID with different values",
    "date_format_unclear": "day/month order unclear",
    "date_stored_as_number": "date stored as a plain number",
    "formula_like_text": "text Excel would run as a formula",
    "id_has_held_row": "entry ID shared with another held row",
    "invalid_date": "date does not exist",
    "invalid_id": "entry ID not 1 to 5 digits",
    "missing_id": "entry ID missing",
    "unknown_category": "category not in the agreed list",
    "unknown_supplier": "supplier not in the supplier list",
}


class Hold(Exception):
    """A value the rules cannot decide. The row goes to the client for review."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(code)
        self.code = code
        self.message = message


# (column, before, after, rules)
Change = tuple[str, str, str, list[str]]


@dataclass
class Row:
    source_row: int
    raw: tuple[Any, ...]
    status: str = "clean"  # clean | duplicate | review | blank
    clean: dict[str, Any] | None = None
    changes: list[Change] = field(default_factory=list)
    reason: str = ""
    message: str = ""
    entry_id: str | None = None

    @property
    def values(self) -> dict[str, Any]:
        """The cleaned values. Only clean and duplicate rows have them."""
        if self.clean is None:
            raise ValueError(f"row {self.source_row} has no cleaned values")
        return self.clean


# --------------------------------------------------------------------------
# Field rules
# --------------------------------------------------------------------------
def collapse(value: str) -> str:
    return " ".join(value.split())


def show(value: object) -> str:
    """How a raw cell is shown in the change log (quotes make spaces visible)."""
    if value is None:
        return "(empty)"
    if isinstance(value, str):
        return '"' + value.replace("\xa0", "<nbsp>") + '"'
    if isinstance(value, datetime):
        return value.date().isoformat() + " (Excel date)"
    if isinstance(value, date):
        return value.isoformat() + " (Excel date)"
    return f"{value} (number)"


def cents_to_text(cents: int) -> str:
    sign = "-" if cents < 0 else ""
    cents = abs(cents)
    return f"{sign}{cents // 100}.{cents % 100:02d}"


def euro(cents: int) -> str:
    """Buyer-facing amount with thousands separators, e.g. 12,345.67."""
    sign = "-" if cents < 0 else ""
    cents = abs(cents)
    return f"{sign}{cents // 100:,}.{cents % 100:02d}"


def text_rule(column: str, raw: object) -> tuple[str | None, list[str]]:
    if raw is None:
        return None, []
    value = raw if isinstance(raw, str) else str(raw)
    cleaned = collapse(value)
    for text in (value, cleaned):  # raw catches a leading tab or CR, too
        if text.startswith(FORMULA_STARTS):
            raise Hold(
                "formula_like_text",
                f"{column} starts with {text[0]!r}, so Excel could run it as a "
                "formula. Please confirm the intended text.",
            )
    return (cleaned or None), (["R1"] if cleaned != raw else [])


def id_rule(raw: object) -> tuple[str, list[str]]:
    width = RULES["id_digits"]
    if raw is None or (isinstance(raw, str) and not raw.strip()):
        raise Hold("missing_id", "Entry ID is empty. Please supply the ID.")
    if isinstance(raw, (int, float)) and not isinstance(raw, bool):
        if raw != int(raw) or raw < 0:
            raise Hold("invalid_id", f"Entry ID {raw} is not a whole number.")
        digits, rules = str(int(raw)), ["R3"]
    elif not isinstance(raw, str):
        raise Hold("invalid_id", f"Entry ID {raw!r} is not 1 to {width} digits.")
    else:
        digits = collapse(raw)
        rules = ["R1"] if digits != raw else []
    if not re.fullmatch(rf"\d{{1,{width}}}", digits):
        raise Hold("invalid_id", f"Entry ID '{raw}' is not 1 to {width} digits.")
    padded = digits.zfill(width)
    if padded != digits and "R3" not in rules:
        rules.append("R3")
    return padded, rules


def date_rule(raw: object) -> tuple[date, list[str]]:
    if isinstance(raw, datetime):
        return raw.date(), []
    if isinstance(raw, date):
        return raw, []
    if raw is None or (isinstance(raw, str) and not raw.strip()):
        raise Hold("missing_date", "Date is empty. Please supply the date.")
    if isinstance(raw, (int, float)) and not isinstance(raw, bool):
        hint = ""
        if 1 <= raw <= 2_958_465:  # Excel's date serial range
            as_excel = date(1899, 12, 30) + timedelta(days=int(raw))
            hint = f" As an Excel date serial it would be {as_excel.isoformat()}."
        raise Hold(
            "date_stored_as_number",
            f"Date is the plain number {raw}.{hint} Please confirm the date.",
        )
    text = collapse(str(raw))
    rules = ["R1", "R4"] if text != raw else ["R4"]
    for pattern in RULES["date_formats"]:
        if found := re.fullmatch(pattern, text):
            try:
                return date(*(int(found[k]) for k in "ymd")), rules
            except ValueError:
                raise Hold(
                    "invalid_date",
                    f"Date '{text}' does not exist in the calendar. "
                    "Please supply the correct date.",
                ) from None
    raise Hold(
        "date_format_unclear",
        f"Date '{text}' is not in an agreed format (2026-03-05 or 05.03.2026), so "
        "day and month order cannot be confirmed. Please supply the date.",
    )


COMMA_DECIMAL = re.compile(r"-?(?:\d{1,3}(?:\.\d{3})+|\d+),\d{1,2}")
POINT_DECIMAL = re.compile(r"-?(?:\d{1,3}(?:,\d{3})+|\d+)\.\d{1,2}")
WHOLE = re.compile(r"-?\d+")
GROUPED_WHOLE = re.compile(r"-?\d{1,3}(?:\.\d{3}){2,}|-?\d{1,3}(?:,\d{3}){2,}")
AMBIGUOUS = re.compile(r"-?[1-9]\d{0,2}[.,]\d{3}")
EXTRA_DECIMALS = re.compile(r"-?\d+[.,]\d{3,}")


def to_cents(canonical: str) -> int:
    """Exact cents from '-1234.5' style text, without floating point."""
    negative = canonical.startswith("-")
    whole, _, frac = canonical.lstrip("-").partition(".")
    cents = int(whole) * 100 + int(frac.ljust(2, "0"))
    return -cents if negative else cents


def amount_rule(raw: object) -> tuple[int, list[str]]:
    if raw is None or (isinstance(raw, str) and not raw.strip()):
        raise Hold("missing_amount", "Amount is empty. Please supply the amount.")
    if isinstance(raw, (int, float)) and not isinstance(raw, bool):
        text = str(raw)
        if not re.fullmatch(r"-?\d+(?:\.\d{1,2})?", text):
            raise Hold(
                "amount_too_many_decimals",
                f"Amount {raw} has more than 2 decimals or is not a plain number. "
                "Please supply the amount in euros and cents.",
            )
        return to_cents(text), []
    if not isinstance(raw, str):
        raise Hold("amount_not_a_number", f"Amount {raw!r} is not a number.")
    text = collapse(raw)
    for mark in RULES["currency_marks"]:
        text = text.replace(mark, "")
    text = text.strip()
    if COMMA_DECIMAL.fullmatch(text):
        canonical = text.replace(".", "").replace(",", ".")
    elif POINT_DECIMAL.fullmatch(text):
        canonical = text.replace(",", "")
    elif WHOLE.fullmatch(text):
        canonical = text
    elif GROUPED_WHOLE.fullmatch(text):  # 1.250.000 or 1,250,000: only one reading
        canonical = text.replace(".", "").replace(",", "")
    elif AMBIGUOUS.fullmatch(text):
        german = text.replace(".", "").replace(",", "")
        english = text.replace(",", ".")
        raise Hold(
            "amount_ambiguous",
            f"Amount '{raw}' could mean {german} or {english} euros. "
            "Please confirm which.",
        )
    elif EXTRA_DECIMALS.fullmatch(text):
        raise Hold(
            "amount_too_many_decimals",
            f"Amount '{raw}' has more than 2 decimals. "
            "Please supply the amount in euros and cents.",
        )
    else:
        raise Hold(
            "amount_not_a_number", f"Amount '{raw}' is not a number. Please supply it."
        )
    return to_cents(canonical), (["R1", "R5"] if collapse(raw) != raw else ["R5"])


def list_rule(
    column: str, raw: object, allowed: list[str], aliases: dict[str, str], rule: str
) -> tuple[str, list[str]]:
    value, rules = text_rule(column, raw)
    if value is None:
        raise Hold(f"missing_{column.lower()}", f"{column} is empty. Please supply it.")
    lookup = {item.casefold(): item for item in allowed}
    lookup.update(aliases)
    match = lookup.get(value.casefold())
    if match is None:
        hint = difflib.get_close_matches(value, allowed, n=1, cutoff=0.8)
        tip = f" Did you mean '{hint[0]}'? It was not changed." if hint else ""
        raise Hold(
            f"unknown_{column.lower()}",
            f"{column} '{value}' is not in the agreed {column.lower()} list.{tip}",
        )
    if match != value:
        rules = [*rules, rule]
    return match, rules


def normalize(raw: tuple[Any, ...]) -> tuple[dict[str, Any], list[Change]]:
    """Apply R1 and R3 to R7 to one row. Raises Hold if a value is undecidable."""
    entry_id, id_rules = id_rule(raw[0])
    day, date_rules = date_rule(raw[1])
    supplier, supplier_rules = list_rule(
        "Supplier", raw[2], RULES["suppliers"], {}, "R7"
    )
    category, category_rules = list_rule(
        "Category", raw[3], RULES["categories"], RULES["category_aliases"], "R6"
    )
    cents, amount_rules = amount_rule(raw[4])
    note, note_rules = text_rule("Note", raw[5])
    clean = dict(zip(FIELDS, (entry_id, day, supplier, category, cents, note), strict=True))
    shown = (entry_id, day.isoformat(), supplier, category, cents_to_text(cents), note)
    changes = [
        (column, show(before), "(empty)" if after is None else after, rules)
        for column, before, after, rules in zip(
            RULES["header"],
            raw,
            shown,
            (
                id_rules,
                date_rules,
                supplier_rules,
                category_rules,
                amount_rules,
                note_rules,
            ),
            strict=True,
        )
        if rules
    ]
    return clean, changes


def is_blank(raw: tuple[Any, ...]) -> bool:
    return all(v is None or (isinstance(v, str) and not v.strip()) for v in raw)


# --------------------------------------------------------------------------
# Row accounting
# --------------------------------------------------------------------------
def clean_rows(raw_rows: list[tuple[Any, ...]]) -> dict[str, Any]:
    """Classify every source row. raw_rows excludes the header; row 2 is first."""
    width = len(RULES["header"])
    if len(raw_rows) > RULES["max_rows"]:
        raise ValueError(f"row_limit_exceeded: more than {RULES['max_rows']} rows")
    rows = []
    for source_row, values in enumerate(raw_rows, 2):
        values = tuple(values) + (None,) * (width - len(values))
        row = Row(source_row, values[:width])
        rows.append(row)
        if is_blank(values):
            row.status = "blank"
            row.changes = [("(whole row)", "(blank row)", "(skipped)", ["R2"])]
            continue
        try:
            row.entry_id = id_rule(values[0])[0]
        except Hold:
            row.entry_id = None
        if any(v is not None for v in values[width:]):
            hold(
                row,
                "value_outside_columns",
                "This row has values to the right of "
                "the Note column. Please say which column they belong to.",
            )
            continue
        try:
            row.clean, row.changes = normalize(row.raw)
        except Hold as exc:
            hold(row, exc.code, exc.message)

    groups = defaultdict(list)
    for row in rows:
        if row.entry_id is not None and row.status in ("clean", "review"):
            groups[row.entry_id].append(row)
    for entry_id, members in groups.items():
        held = [r for r in members if r.status == "review"]
        ok = [r for r in members if r.status == "clean"]
        if held and ok:
            numbers = ", ".join(str(r.source_row) for r in held)
            for r in ok:
                hold(
                    r,
                    "id_has_held_row",
                    f"Entry ID {entry_id} also appears in row "
                    f"{numbers}, which needs your decision, so this row is held too.",
                )
            continue
        variants = {tuple(r.values.items()) for r in ok}
        if len(variants) > 1:
            differing = [
                RULES["header"][i]
                for i, key in enumerate(FIELDS)
                if len({r.values[key] for r in ok}) > 1
            ]
            numbers = ", ".join(str(r.source_row) for r in ok)
            for r in ok:
                hold(
                    r,
                    "conflicting_id",
                    f"Entry ID {entry_id} appears in rows "
                    f"{numbers} with a different {' and '.join(differing)}. "
                    "Please say which row is correct.",
                )
            continue
        for r in ok[1:]:
            r.status = "duplicate"
            r.changes = [
                (
                    "(whole row)",
                    f"duplicate of row {ok[0].source_row}",
                    "(removed)",
                    ["R8"],
                )
            ]

    counts = Counter(r.status for r in rows)
    clean = [r for r in rows if r.status == "clean"]
    duplicates = [r for r in rows if r.status == "duplicate"]
    review = [r for r in rows if r.status == "review"]
    data_rows = len(rows) - counts["blank"]
    if data_rows != len(clean) + len(duplicates) + len(review):
        raise AssertionError("reconciliation failed")
    change_log = [
        (r.source_row, column, before, after, ", ".join(rules))
        for r in rows
        if r.status in ("clean", "duplicate", "blank")
        for column, before, after, rules in r.changes
    ]
    rule_counts = Counter(
        rule for *_, rules in change_log for rule in rules.split(", ")
    )
    by_category: Counter[str] = Counter()
    for r in clean:
        by_category[r.values["category"]] += r.values["amount"]
    return {
        "rows": rows,
        "clean": clean,
        "review": review,
        "change_log": change_log,
        "summary": {
            "sheet_rows": len(rows),
            "blank_rows": counts["blank"],
            "data_rows": data_rows,
            "clean_rows": len(clean),
            "duplicates_removed": len(duplicates),
            "held_for_review": len(review),
            "change_log_entries": len(change_log),
            "clean_total_cents": sum(r.values["amount"] for r in clean),
            "duplicate_total_cents": sum(r.values["amount"] for r in duplicates),
            "review_reasons": dict(sorted(Counter(r.reason for r in review).items())),
            "rule_counts": {key: rule_counts.get(key, 0) for key in RULE_TEXT},
            "ids_from_numbers": sum(
                1
                for _, column, before, _, rules in change_log
                if column == RULES["header"][0]
                and "R3" in rules
                and before.endswith("(number)")
            ),
            "category_totals_cents": dict(sorted(by_category.items())),
        },
    }


def hold(row: Row, code: str, message: str) -> None:
    """Send a row to needs_review unchanged; its tentative changes are dropped."""
    row.status, row.reason, row.message = "review", code, message
    row.clean, row.changes = None, []


# --------------------------------------------------------------------------
# Reading and writing
# --------------------------------------------------------------------------
def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def read_rows(path: Path) -> list[tuple[Any, ...]]:
    workbook = load_workbook(path, read_only=True, data_only=True)
    try:
        if RULES["sheet"] not in workbook.sheetnames:
            raise ValueError(
                f"missing_sheet: expected a sheet named {RULES['sheet']!r}"
            )
        rows: list[tuple[Any, ...]] = []
        iterator = workbook[RULES["sheet"]].iter_rows(values_only=True)
        header = next(iterator, ())
        width = len(RULES["header"])
        names = [collapse(h) if isinstance(h, str) else h for h in header[:width]]
        if names != RULES["header"] or any(h is not None for h in header[width:]):
            raise ValueError(f"unexpected_header: expected {RULES['header']}")
        pending_blank = 0  # blank rows only count if data follows them
        for values in iterator:
            if is_blank(values):
                pending_blank += 1
                continue
            rows.extend([()] * pending_blank)
            pending_blank = 0
            rows.append(values)
            if len(rows) > RULES["max_rows"]:
                raise ValueError(
                    f"row_limit_exceeded: more than {RULES['max_rows']} rows"
                )
        return rows
    finally:
        workbook.close()


def deterministic_xlsx(workbook: Workbook) -> bytes:
    """Save with fixed timestamps so the same input gives the same file."""
    buffer = io.BytesIO()
    workbook.save(buffer)
    stamp = "2026-01-01T00:00:00Z"
    source = zipfile.ZipFile(io.BytesIO(buffer.getvalue()))
    output = io.BytesIO()
    with zipfile.ZipFile(output, "w", zipfile.ZIP_DEFLATED) as target:
        for name in source.namelist():
            data = source.read(name)
            if name == "docProps/core.xml":
                data = re.sub(
                    rb"(<dcterms:(created|modified)[^>]*>)[^<]*",
                    rb"\g<1>" + stamp.encode(),
                    data,
                )
            info = zipfile.ZipInfo(name, FIXED_TIMESTAMP)
            info.compress_type = zipfile.ZIP_DEFLATED
            target.writestr(info, data)
    return output.getvalue()


HEADER_FONT = Font(bold=True, color="FFFFFF")
HEADER_FILL = PatternFill("solid", fgColor="1F4E78")


def write_sheet(
    ws: Worksheet,
    header: list[str],
    rows: list[list[Any]],
    formats: dict[int, str] | None = None,
) -> None:
    formats = formats or {}
    ws.append(header)
    for cell in ws[1]:
        cell.font, cell.fill = HEADER_FONT, HEADER_FILL
        cell.alignment = Alignment(vertical="center")
    for values in rows:
        ws.append([None] * len(values))
        for col, value in enumerate(values, 1):
            cell = ws.cell(ws.max_row, col)
            cell.value = value
            if isinstance(value, str):
                cell.data_type = "s"  # never let text become a formula
                cell.number_format = "@"
            elif col in formats and value is not None:
                cell.number_format = formats[col]
    ws.freeze_panes = "A2"
    for col, title in enumerate(header, 1):
        lengths = [len(str(title))] + [
            len(str(r[col - 1])) for r in rows if r[col - 1] is not None
        ]
        ws.column_dimensions[get_column_letter(col)].width = min(
            max(*lengths, 6) + 2, 70
        )


def raw_cell(value: Any) -> Any:
    return value.date() if isinstance(value, datetime) else value


def build_workbook(result: dict[str, Any], input_name: str, input_hash: str) -> Workbook:
    header = RULES["header"]
    workbook = Workbook()
    clean_ws = workbook.worksheets[0]
    clean_ws.title = "clean"
    write_sheet(
        clean_ws,
        [*header, "Source row"],
        [
            [
                r.clean["entry_id"],
                r.clean["date"],
                r.clean["supplier"],
                r.clean["category"],
                to_decimal(r.clean["amount"]),
                r.clean["note"],
                r.source_row,
            ]
            for r in result["clean"]
        ],
        {2: "yyyy-mm-dd", 5: "#,##0.00"},
    )
    clean_ws.auto_filter.ref = clean_ws.dimensions

    review_ws = workbook.create_sheet("needs_review")
    write_sheet(
        review_ws,
        ["Source row", "Reason", "What we need from you", *header],
        [
            [r.source_row, r.reason, r.message, *map(raw_cell, r.raw)]
            for r in result["review"]
        ],
        {5: "yyyy-mm-dd"},
    )

    log_ws = workbook.create_sheet("change_log")
    write_sheet(
        log_ws,
        ["Row", "Column", "Before", "After", "Rule"],
        [list(entry) for entry in result["change_log"]],
    )

    s = result["summary"]
    summary_rows = [
        ["Source file", input_name],
        ["Source SHA-256 (unchanged)", input_hash],
        ["Sheet rows read (without header)", s["sheet_rows"]],
        ["Blank rows skipped (R2)", s["blank_rows"]],
        ["Data rows in", s["data_rows"]],
        ["Clean rows", s["clean_rows"]],
        ["Duplicates removed (R8)", s["duplicates_removed"]],
        ["Held for review", s["held_for_review"]],
        ["Reconciliation", reconciliation_line(s)],
        ["Clean total EUR", to_decimal(s["clean_total_cents"])],
        ["Clean total EUR (exact text)", cents_to_text(s["clean_total_cents"])],
        [
            "Duplicate amount not counted twice EUR",
            to_decimal(s["duplicate_total_cents"]),
        ],
        ["Change log entries", s["change_log_entries"]],
        ["Entry IDs restored to 5-digit text (R3)", s["rule_counts"]["R3"]],
        ["Entry IDs that had been stored as numbers", s["ids_from_numbers"]],
        [None, None],
        ["Clean total by category", "EUR"],
        *[[name, to_decimal(c)] for name, c in s["category_totals_cents"].items()],
        [None, None],
        ["Held rows by reason", "Rows"],
        *[[reason_label(reason), n] for reason, n in s["review_reasons"].items()],
        [None, None],
        ["Rule", "Change log entries"],
        *[[f"{key} {RULE_TEXT[key]}", s["rule_counts"][key]] for key in RULE_TEXT],
    ]
    summary_ws = workbook.create_sheet("summary")
    write_sheet(summary_ws, ["Item", "Value"], summary_rows)
    money_labels = set(s["category_totals_cents"])
    for label, value in summary_ws.iter_rows(min_row=2):
        if isinstance(value.value, Decimal) and (
            "EUR" in str(label.value) or label.value in money_labels
        ):
            value.number_format = "#,##0.00"
        if label.value in ("Clean total by category", "Held rows by reason", "Rule"):
            label.font = value.font = Font(bold=True)
    workbook.properties.creator = "clean_expenses.py"
    return workbook


def to_decimal(cents: int) -> Decimal:
    return Decimal(cents_to_text(cents))  # exact, independent of Decimal context


def reconciliation_line(s: dict[str, Any]) -> str:
    ok = (
        s["data_rows"]
        == s["clean_rows"] + s["duplicates_removed"] + s["held_for_review"]
    )
    return (
        f"{s['data_rows']} in = {s['clean_rows']} clean + {s['duplicates_removed']} "
        f"duplicates + {s['held_for_review']} review ({'OK' if ok else 'MISMATCH'})"
    )


def csv_text(result: dict[str, Any]) -> str:
    stream = io.StringIO()
    writer = csv.writer(stream, lineterminator="\n")
    writer.writerow([*RULES["header"], "Source row"])
    for r in result["clean"]:
        c = r.clean
        writer.writerow(
            [
                c["entry_id"],
                c["date"].isoformat(),
                c["supplier"],
                c["category"],
                cents_to_text(c["amount"]),
                c["note"] or "",
                r.source_row,
            ]
        )
    return stream.getvalue()


def reason_label(reason: str) -> str:
    return f"{reason}: {REASON_LABELS.get(reason, reason.replace('_', ' '))}"


def restored_id_example(result: dict[str, Any]) -> str:
    """The restored ID that had lost the most leading zeros, for the report."""
    restored = [
        (len(after) - len(before.split()[0]), row, before.split()[0], after)
        for row, column, before, after, _ in result["change_log"]
        if column == RULES["header"][0] and before.endswith("(number)")
    ]
    if not restored:
        return "none had been stored as numbers in this file"
    _, row, number, entry_id = max(restored, key=lambda x: (x[0], -x[1]))
    return f"row {row} had {number} stored as a number and now reads {entry_id}"


def report_text(result: dict[str, Any]) -> str:
    s = result["summary"]
    reasons = "; ".join(
        f"{REASON_LABELS.get(reason, reason)}: {n}"
        for reason, n in sorted(s["review_reasons"].items(), key=lambda x: -x[1])
    )
    return (
        "Sample report on synthetic data, not client work.\n\n"
        "# Cleanup report: expenses_raw.xlsx\n\n"
        f"I read {s['sheet_rows']} rows from your Expenses sheet and accounted for "
        f"every one. {s['clean_rows']} rows are clean and ready to use in the "
        f"`clean` sheet, totalling EUR {euro(s['clean_total_cents'])}. I removed "
        f"{s['duplicates_removed']} duplicate rows, so EUR "
        f"{euro(s['duplicate_total_cents'])} is no longer counted twice, and skipped "
        f"{s['blank_rows']} blank rows. Every change to a cell is listed in the "
        f"`change_log` sheet ({s['change_log_entries']} entries, each with the rule "
        "that made it). Entry IDs keep their leading zeros as text (for example, "
        f"{restored_id_example(result)}). {s['held_for_review']} rows need your "
        "decision and were not guessed or changed: they are in the `needs_review` sheet with the original "
        f"values and a short question each ({reasons}). Your original file was not "
        "modified; its SHA-256 fingerprint is in the `summary` sheet. Once you "
        "answer the review questions, I add those rows and send the final file.\n"
    )


def write_outputs(input_path: Path, output_dir: Path) -> dict[str, Any]:
    input_path, output_dir = input_path.resolve(), output_dir.resolve()
    if input_path.parent == output_dir:
        raise ValueError("output_dir must differ from the input file's folder")
    if output_dir.exists():
        unknown = sorted(
            p.name for p in output_dir.iterdir() if p.name not in OUTPUT_NAMES
        )
        if unknown:
            raise ValueError(f"output_dir contains other files: {unknown}")
    before = sha256(input_path)
    result = clean_rows(read_rows(input_path))
    xlsx = deterministic_xlsx(build_workbook(result, input_path.name, before))
    files = {
        "expenses_clean.xlsx": xlsx,
        "expenses_clean.csv": csv_text(result).encode("utf-8-sig"),
        "REPORT.md": report_text(result).encode("utf-8"),
    }
    output_dir.mkdir(parents=True, exist_ok=True)
    for name, data in files.items():
        (output_dir / name).write_bytes(data)
    if sha256(input_path) != before:
        raise AssertionError("input file changed during the run")
    result["summary"]["input_sha256"] = before
    return result


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("input", type=Path, help="raw .xlsx workbook (read only)")
    parser.add_argument("output_dir", type=Path, help="folder for the clean files")
    args = parser.parse_args(argv)
    s = write_outputs(args.input, args.output_dir)["summary"]
    print(f"Sheet rows read:     {s['sheet_rows']}")
    print(f"Blank rows skipped:  {s['blank_rows']}")
    print(f"Data rows in:        {s['data_rows']}")
    print(f"Clean rows:          {s['clean_rows']}")
    print(f"Duplicates removed:  {s['duplicates_removed']}")
    print(f"Held for review:     {s['held_for_review']}")
    print(f"Reconciliation:      {reconciliation_line(s)}")
    print(f"Clean total EUR:     {euro(s['clean_total_cents'])}")
    print(f"Change log entries:  {s['change_log_entries']}")
    print(f"Input SHA-256:       {s['input_sha256']} (unchanged)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
