"""Reconcile a shop order export, a payment export and a CRM export into one workbook.

Usage: python reconcile.py --orders ORDERS --payments PAYMENTS --customers CRM --out FOLDER
Every link follows one of RULES. Nothing is matched by similarity: a record that no rule
covers goes to the "exceptions" sheet with a reason. Input files are only read.
"""

from __future__ import annotations

import argparse
import csv
import re
from collections import Counter, defaultdict
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any

from openpyxl import Workbook, load_workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

Row = list[Any]  # one sheet row: text, numbers, dates and empty cells mixed
Record = dict[str, Any]  # one export row, keyed by our column names

# --- Configuration: edit here when an export changes ------------------------
CONFIG: dict[str, Any] = {
    # An order number is digits, optionally after "SO-", "SO ", "#" or "Order".
    "id_pattern": r"^(?:SO[-\s]?|ORDER\s*#?\s*|#)?(\d{1,9})$",
    # Allowed gap between received and due amount for "paid", in cents.
    "amount_tolerance_cents": 0,
    "currency": "EUR",
    "date_formats": ["%Y-%m-%d", "%d.%m.%Y", "%d/%m/%Y", "%Y-%m-%dT%H:%M:%S"],
    "csv_delimiter": ",",
    "csv_encoding": "utf-8-sig",  # e.g. "cp1252" for an export from older Windows software
    # Payment row types and how they count: +1 money received, -1 money returned.
    "payment_types": {"payment": 1, "refund": -1},
    # Our name for a column -> the header used in the export.
    "orders_columns": {
        "id": "Order No",
        "date": "Order Date",
        "email": "Customer Email",
        "total": "Total EUR",
    },
    "payments_columns": {
        "id": "transaction_id",
        "date": "date",
        "reference": "reference",
        "amount": "amount",
        "currency": "currency",
        "type": "type",
    },
    "customers_columns": {"id": "Customer ID", "name": "Name", "email": "E-Mail", "city": "City"},
}
STATUSES = ("paid", "unpaid", "underpaid", "overpaid", "refunded")
RULES = [
    (
        "Order numbers are compared after removing spaces, upper/lower case, the prefixes 'SO-', "
        "'SO ', '#' and 'Order', and leading zeros: '#1042', '1042', 'SO-1042' and 'so-01042' are "
        "the same order. Any other text is not read as an order number."
    ),
    "E-mail addresses are compared after removing all spaces and converting to lower case.",
    (
        "CRM rows with the same cleaned e-mail are one customer. The row with the lowest Customer ID "
        "is kept; an empty name or city is taken from the next row in ID order."
    ),
    "An order is linked to a customer only by exact cleaned e-mail. Names are never compared.",
    (
        "A payment is linked to an order only by its cleaned reference. Amounts and dates are never "
        "used to guess an order."
    ),
    (
        "An order row is not reconciled (exception) if its number is unreadable or appears twice, or "
        "its total is unreadable."
    ),
    (
        "A payment row is not linked (exception) if its transaction ID is missing or already counted, "
        "its amount is unreadable, its currency is not {currency}, or its reference is not exactly "
        "one reconciled order."
    ),
    (
        "Rows with type 'refund' count as money returned (negative), whatever sign the export uses. "
        "Rows of any other type than {type_list} (for example chargebacks or fees) are not linked "
        "and go to exceptions."
    ),
    (
        "Status, with a tolerance of {amount_tolerance_cents} cent(s): unpaid = no linked payment; "
        "refunded = has a refund and net received is 0.00; paid = net received equals the order "
        "total within the tolerance; underpaid / overpaid = net received is below / above it."
    ),
    "Underpaid, overpaid and customer-not-in-CRM orders are also listed as exceptions.",
    "All amounts are calculated in whole cents, so every total is exact.",
    (
        "Check: the order IDs and transaction IDs written to orders_reconciled and exceptions are "
        "counted again and compared with the input files; each ID must appear exactly as often as "
        "in the input."
    ),
]
LEDGER_COLUMNS = (
    "order_id order_no order_date customer_id customer_name customer_email city "
    "order_total_EUR received_EUR difference_EUR payment_count transaction_ids "
    "last_payment_date status"
).split()


# --- Cleaning helpers --------------------------------------------------------
def norm_id(value: object, pattern: str = CONFIG["id_pattern"]) -> str | None:
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    if value is None or isinstance(value, bool):
        return None
    match = re.match(pattern, str(value).strip().upper())
    return str(int(match.group(1))) if match else None


def norm_email(value: object) -> str:
    return re.sub(r"\s+", "", str(value or "")).lower()


def clean_text(value: object) -> str:
    text = " ".join(str(value or "").split())
    return text.title() if text.islower() or text.isupper() else text


def to_cents(value: object) -> int | None:
    """Exact cents from 49.9, '49.90' or '49,90'. More than 2 decimals is not guessed."""
    if isinstance(value, bool):
        return None
    text = repr(value) if isinstance(value, float) else str(value or "").strip().replace(" ", "")
    if "," in text and "." not in text:
        text = text.replace(",", ".")
    try:
        amount = Decimal(text)
        return int(amount * 100) if amount == amount.quantize(Decimal("0.01")) else None
    except InvalidOperation:
        return None


def parse_date(value: object, formats: list[str]) -> date | None:
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    for fmt in formats:
        try:
            return datetime.strptime(str(value).strip(), fmt).date()
        except ValueError:
            continue
    return None


def natural_key(value: object) -> list[int | str]:
    """Sort 'C-9' before 'C-10': digit runs compare as numbers."""
    return [int(t) if t.isdigit() else t.lower() for t in re.split(r"(\d+)", str(value or ""))]


def eur(cents: int) -> Decimal:
    return Decimal(cents).scaleb(-2)


def read_table(path: Path, columns: dict[str, str], delimiter: str = ",", encoding: str = "utf-8-sig") -> list[Record]:
    """Rows of a .csv or .xlsx file as dicts keyed by our column names, plus "row"."""
    raw: list[Row]
    if path.suffix.lower() == ".csv":
        try:
            with open(path, newline="", encoding=encoding) as handle:
                raw = list(csv.reader(handle, delimiter=delimiter))
        except UnicodeDecodeError:
            raise SystemExit(
                f"{path.name}: cannot be read as {encoding}. Set 'csv_encoding' in CONFIG, "
                "for example to 'cp1252', and run again."
            ) from None
    else:
        wb = load_workbook(path, read_only=True, data_only=True)
        raw = [list(r) for r in wb.worksheets[0].iter_rows(values_only=True)]
        wb.close()
    header = [str(h or "").strip() for h in raw[0]]
    missing = [name for name in columns.values() if name not in header]
    if missing:
        raise SystemExit(f"{path.name}: missing column(s) {missing}; found {header}")
    pos = {key: header.index(name) for key, name in columns.items()}
    rows: list[Record] = []
    for number, values in enumerate(raw[1:], start=2):
        if any(v not in (None, "") for v in values):
            rows.append({k: values[i] if i < len(values) else None for k, i in pos.items()})
            rows[-1]["row"] = number
    return rows


# --- Matching ----------------------------------------------------------------
def reconcile(
    orders: list[Record],
    payments: list[Record],
    customers: list[Record],
    cfg: dict[str, Any] = CONFIG,
) -> dict[str, Any]:
    tol, pattern, fmts = cfg["amount_tolerance_cents"], cfg["id_pattern"], cfg["date_formats"]
    exceptions: list[Row] = []

    def flag(kind: str, record: object, reason: str, action: str, cents: int | None = None) -> None:
        amount = None if cents is None else eur(cents)
        exceptions.append([kind, str(record).strip(), reason, amount, action])

    # Customers: one record per cleaned e-mail, lowest Customer ID kept.
    groups = defaultdict(list)
    for c in customers:
        if norm_email(c["email"]):
            groups[norm_email(c["email"])].append(c)
        else:
            flag("customer record", c["id"], "CRM row has no e-mail", "Add the e-mail in the CRM")
    crm: dict[str, Row] = {}
    duplicates: list[Row] = []
    for email, recs in groups.items():
        recs.sort(key=lambda c: natural_key(c["id"]))
        name, city = (next((r[k] for r in recs if clean_text(r[k])), "") for k in ("name", "city"))
        crm[email] = [recs[0]["id"], clean_text(name), email, clean_text(city)]
        for r in recs if len(recs) > 1 else []:
            result = "kept" if r is recs[0] else f"merged into {recs[0]['id']}"
            duplicates.append([email, r["id"], r["name"], r["email"], r["city"], result])

    # Orders: reconciled only with a readable, unique order number and a readable total.
    counts: defaultdict[str | None, int] = defaultdict(int)
    for o in orders:
        counts[norm_id(o["id"], pattern)] += 1
    usable: dict[str | None, Record] = {}
    rejected: list[Record] = []
    for o in orders:
        no, cents = norm_id(o["id"], pattern), to_cents(o["total"])
        why = None
        if no is None:
            why = "order number not readable"
        elif counts[no] > 1:
            why = f"order number {no} appears {counts[no]} times"
        elif cents is None:
            why = f"total not readable: {o['total']!r}"
        if why:
            flag("order not reconciled", o["id"], why, "Correct the shop export and re-run")
            rejected.append(o)
        else:
            usable[no] = dict(o, no=no, cents=cents, pays=[])

    # Payments: linked only by reference to exactly one reconciled order.
    seen: set[str] = set()
    unlinked: list[Record] = []
    for p in payments:
        tx, no = str(p["id"] or "").strip(), norm_id(p["reference"], pattern)
        cents, repeated = to_cents(p["amount"]), tx in seen
        kind = str(p["type"] or "").strip().lower()
        sign = cfg["payment_types"].get(kind)
        if cents is not None and sign == -1:
            cents = -abs(cents)
        why = None
        if not tx or repeated:
            why = f"transaction ID {tx} already counted" if tx else "transaction ID missing"
        elif cents is None:
            why = f"amount not readable: {p['amount']!r}"
        elif str(p["currency"] or "").strip().upper() != cfg["currency"]:
            why = f"currency is {p['currency']!r}, expected {cfg['currency']}"
        elif sign is None:
            why = f"type {p['type']!r} is not one of {', '.join(cfg['payment_types'])}"
        elif no is None:
            why = f"reference {p['reference']!r} is not an order number"
        elif no not in usable:
            why = f"reference {p['reference']!r}: no reconciled order {no}"
        seen.add(tx)
        when = parse_date(p["date"], fmts)
        if when is None:
            flag("date not recognised", tx, f"payment date {p['date']!r}", "Add the date format")
        if why:
            action = "None, repeated row left out" if repeated else "Tell us the correct order"
            flag("payment not linked", tx, why, action, cents)
            unlinked.append(dict(p, cents=cents))
        else:
            usable[no]["pays"].append(dict(p, cents=cents, when=when))

    # Status per order.
    ledger: list[Row] = []
    for o in usable.values():
        pays, oid = o["pays"], str(o["id"]).strip()
        net = sum(p["cents"] for p in pays)
        diff = net - o["cents"]
        if not pays:
            status = "unpaid"
        elif net == 0 and any(p["cents"] < 0 for p in pays):
            status = "refunded"
        elif abs(diff) <= tol:
            status = "paid"
        else:
            status = "underpaid" if diff < 0 else "overpaid"
            action = "Collect the rest or write it off" if diff < 0 else "Refund or keep as credit"
            flag("order needs decision", oid, f"{status} by EUR {eur(abs(diff))}", action, diff)
        customer = crm.get(norm_email(o["email"]))
        if customer is None:
            why = f"customer e-mail {o['email']!r} not in CRM"
            flag("order needs decision", oid, why, "Add the customer to the CRM or fix the e-mail")
        when = parse_date(o["date"], fmts)
        if when is None:
            flag("date not recognised", oid, f"order date {o['date']!r}", "Add the date format")
        last = max((p["when"] for p in pays if p["when"]), default=None)
        head = [oid, int(o["no"]), when or o["date"], *(customer or [None] * 4)]
        money = [eur(o["cents"]), eur(net), eur(diff), len(pays)]
        ledger.append(head + money + [", ".join(str(p["id"]) for p in pays), last, status])

    linked = [p for o in usable.values() for p in o["pays"]]
    return {
        "ledger": ledger,
        "exceptions": exceptions,
        "duplicates": duplicates,
        "by_status": {s: [r for r in ledger if r[-1] == s] for s in STATUSES},
        "counts": {
            "orders_in": len(orders),
            "orders_reconciled": len(ledger),
            "orders_not_reconciled": len(rejected),
            "payments_in": len(payments),
            "payments_linked": len(linked),
            "payments_not_linked": len(unlinked),
            "customers_in": len(customers),
            "customers_unique": len(crm),
            "exceptions": len(exceptions),
        },
        "linked_cents": sum(p["cents"] for p in linked),
        "unlinked_cents": sum(p["cents"] or 0 for p in unlinked),
        **appears_once(orders, payments, ledger, exceptions),
    }


def appears_once(
    orders: list[Record], payments: list[Record], ledger: list[Row], exceptions: list[Row]
) -> dict[str, bool]:
    """Recount the IDs written to the output sheets and compare them with the input files."""
    written_orders = [r[0] for r in ledger]
    written_orders += [e[1] for e in exceptions if e[0] == "order not reconciled"]
    written_tx = [tx for r in ledger if r[11] for tx in r[11].split(", ")]
    written_tx += [e[1] for e in exceptions if e[0] == "payment not linked"]
    return {
        "orders_once": Counter(written_orders) == Counter(str(o["id"]).strip() for o in orders),
        "payments_once": Counter(written_tx) == Counter(str(p["id"] or "").strip() for p in payments),
    }


# --- Writing -----------------------------------------------------------------
FORMULA_START = ("=", "+", "-", "@", "\t", "\r")


def add_sheet(wb: Workbook, title: str, header: list[str], rows: list[Row], autofilter: bool = True) -> None:
    ws = wb.create_sheet(title)
    for row in [header, *rows]:
        ws.append(row)
        for cell in ws[ws.max_row]:  # text from the exports is stored as text, never a formula
            if isinstance(cell.value, str) and cell.value.startswith(FORMULA_START):
                cell.data_type = "s"
    for cell in ws[1]:
        cell.font, cell.fill = Font(bold=True, color="FFFFFF"), PatternFill("solid", "1F4E78")
    for column in ws.iter_cols():
        width = max(len(str(c.value)) if c.value is not None else 0 for c in column)
        ws.column_dimensions[get_column_letter(column[0].column)].width = min(width + 2, 80)
        for c in column[1:]:
            if isinstance(c.value, Decimal):
                c.number_format = "#,##0.00"
            elif isinstance(c.value, date):
                c.number_format = "yyyy-mm-dd"
            elif isinstance(c.value, str) and len(c.value) > 80:
                c.alignment = Alignment(wrap_text=True, vertical="top")
    ws.freeze_panes = "A2"
    if autofilter and rows:
        ws.auto_filter.ref = ws.dimensions


def summary_rows(res: dict[str, Any]) -> list[Row]:
    n = res["counts"]
    rows: list[Row] = []
    for status, items in res["by_status"].items():
        due, got = (sum((r[i] for r in items), Decimal("0.00")) for i in (7, 8))
        rows.append([f"orders {status}", len(items), due, got, got - due])
    rows.append(["orders total", len(res["ledger"]), *(sum(r[i] for r in rows) for i in (2, 3, 4))])
    linked, unlinked = eur(res["linked_cents"]), eur(res["unlinked_cents"])
    ok = {True: "OK", False: "FAILED"}
    return rows + [
        [],
        ["payment rows linked to an order", n["payments_linked"], None, linked],
        ["payment rows not linked (exceptions)", n["payments_not_linked"], None, unlinked],
        ["payment rows total", n["payments_in"], None, linked + unlinked],
        [],
        ["check: order rows in orders file", n["orders_in"]],
        ["check: reconciled + not reconciled", n["orders_reconciled"] + n["orders_not_reconciled"]],
        ["check: each order ID written exactly as often as in the input", ok[res["orders_once"]]],
        ["check: payment rows in payments file", n["payments_in"]],
        ["check: linked + not linked", n["payments_linked"] + n["payments_not_linked"]],
        ["check: each transaction ID written as often as in the input", ok[res["payments_once"]]],
        [],
        ["exceptions to decide", n["exceptions"]],
        ["CRM rows", n["customers_in"]],
        ["unique customers after merging duplicates", n["customers_unique"]],
    ]


def write_outputs(res: dict[str, Any], cfg: dict[str, Any], out: Path, names: list[str]) -> str:
    out.mkdir(parents=True, exist_ok=True)
    wb = Workbook()
    wb.remove(wb.worksheets[0])
    money = ["order total EUR", "received EUR", "difference EUR"]
    add_sheet(wb, "summary", ["item", "count", *money], summary_rows(res), autofilter=False)
    add_sheet(wb, "orders_reconciled", LEDGER_COLUMNS, res["ledger"])
    head = ["#", "type", "record", "reason", "amount_EUR", "suggested action"]
    add_sheet(wb, "exceptions", head, [[n, *e] for n, e in enumerate(res["exceptions"], 1)])
    head = ["cleaned_email", "customer_id", "name_in_crm", "email_in_crm", "city_in_crm", "result"]
    add_sheet(wb, "customer_duplicates", head, res["duplicates"])
    type_list = " / ".join(f"'{t}'" for t in cfg["payment_types"])
    rules = [[n, r.format(**cfg, type_list=type_list)] for n, r in enumerate(RULES, 1)]
    add_sheet(wb, "rules", ["#", "rule"], rules, autofilter=False)
    try:
        wb.save(out / "reconciliation.xlsx")
    except PermissionError:
        raise SystemExit(
            f"Cannot write {out / 'reconciliation.xlsx'}: it is probably open in Excel. "
            "Close the workbook and run again."
        ) from None

    n, once = res["counts"], res["orders_once"] and res["payments_once"]
    lines = [f"# Reconciliation report\n\nInputs: {', '.join(names)}. Workbook: `reconciliation.xlsx`."]
    lines += ["", "| Status | Orders | Order total EUR | Received EUR |", "|---|---:|---:|---:|"]
    for row in summary_rows(res)[: len(STATUSES) + 1]:
        lines.append(f"| {row[0][7:]} | {row[1]} | {row[2]:,.2f} | {row[3]:,.2f} |")
    lines += [
        "",
        f"- {n['payments_linked']} of {n['payments_in']} payment rows are linked to an order.",
        (
            f"- Every order ID and transaction ID appears in the output exactly as often as in the "
            f"input: {'yes' if once else 'NO, see summary'}."
        ),
        (
            f"- The CRM has {n['customers_in']} rows for {n['customers_unique']} customers. "
            "Duplicates are listed in `customer_duplicates`."
        ),
        f"\n## {n['exceptions']} items to decide (sheet `exceptions`)\n",
    ]
    for i, (kind, record, reason, amount, action) in enumerate(res["exceptions"], 1):
        amount = f" (EUR {amount})" if kind == "payment not linked" and amount is not None else ""
        step = action[0].lower() + action[1:]
        lines.append(f"{i}. {kind}, {record}{amount}: {reason}. Next step: {step}.")
    lines.append("\nNext month: run the same command on the new exports (see HOW_TO_RERUN.md).\n")
    report = "\n".join(lines)
    (out / "REPORT.md").write_text(report, encoding="utf-8")
    return report


def main(argv: list[str] | None = None) -> dict[str, Any]:
    parser = argparse.ArgumentParser(description="Reconcile orders, payments and customers.")
    for name in ("orders", "payments", "customers"):
        parser.add_argument(f"--{name}", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True, help="folder for the results")
    parser.add_argument("--tolerance-cents", type=int, default=CONFIG["amount_tolerance_cents"])
    args = parser.parse_args(argv)
    inputs = [args.orders, args.payments, args.customers]
    if args.out.resolve() in {p.resolve().parent for p in inputs}:
        parser.error("--out must be a different folder from the input files")
    cfg = dict(CONFIG, amount_tolerance_cents=args.tolerance_cents)
    orders, payments, customers = (
        read_table(path, cfg[f"{key}_columns"], cfg["csv_delimiter"], cfg["csv_encoding"])
        for path, key in zip(inputs, ("orders", "payments", "customers"), strict=True)
    )
    res = reconcile(orders, payments, customers, cfg)
    print(write_outputs(res, cfg, args.out, [p.name for p in inputs]))
    return res


if __name__ == "__main__":
    main()
