"""Tests for reconcile.py: cleaning rules, every status case, invariants and README numbers."""

from __future__ import annotations

import csv
import hashlib
import re
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any, Never

import pytest
from openpyxl import Workbook, load_workbook

import make_sample_data
import reconcile as rc

HERE = Path(__file__).resolve().parents[1]
DATA = HERE / "data"
INPUTS = [DATA / "orders.xlsx", DATA / "payments.csv", DATA / "customers.xlsx"]
Sample = tuple[dict[str, Any], Path]  # the results and the folder they were written to
SHEETS = ["summary", "orders_reconciled", "exceptions", "customer_duplicates", "rules"]


def run(out: Path, *extra: str) -> dict[str, Any]:
    orders, payments, customers = (str(p) for p in INPUTS)
    argv = ["--orders", orders, "--payments", payments, "--customers", customers]
    return rc.main([*argv, "--out", str(out), *extra])


def sheet_values(path: Path) -> dict[str, list[rc.Row]]:
    wb = load_workbook(path, data_only=True)
    return {ws.title: [list(r) for r in ws.iter_rows(values_only=True)] for ws in wb.worksheets}


@pytest.fixture(scope="module")
def sample(tmp_path_factory: pytest.TempPathFactory) -> Sample:
    out = tmp_path_factory.mktemp("out")
    return run(out), out


# --- Cleaning rules ---------------------------------------------------------
@pytest.mark.parametrize(
    "raw",
    ["#1042", "1042", "SO-1042", "so-1042", "SO 1042", "so-01042", " Order 1042 ", "ORDER #1042"]
    + [1042, 1042.0],
)
def test_order_number_variants_normalise_to_one_key(raw: int | float | str) -> None:
    assert rc.norm_id(raw) == "1042"


@pytest.mark.parametrize(
    "raw", ["INV-7781", "1042a", "SO--1042", "", None, "12.5", 1042.5, True, "#", "SO-"]
)
def test_unreadable_order_numbers_are_not_guessed(raw: bool | float | str | None) -> None:
    assert rc.norm_id(raw) is None


def test_email_and_text_cleaning() -> None:
    assert rc.norm_email("  Anna.Becker1@Example.COM ") == "anna.becker1@example.com"
    assert rc.norm_email("anna.becker1 @example.com") == "anna.becker1@example.com"
    assert rc.clean_text("  anna   becker ") == "Anna Becker"
    assert rc.clean_text("Anna von Becker") == "Anna von Becker"


@pytest.mark.parametrize(
    ("raw", "cents"),
    [(49.9, 4990), ("49.90", 4990), ("49,90", 4990), (" -89.00 ", -8900), (10, 1000), (0.1, 10)],
)
def test_amounts_become_exact_cents(raw: float | int | str, cents: int) -> None:
    assert rc.to_cents(raw) == cents


@pytest.mark.parametrize("raw", ["1.005", "abc", "", None, True, "1,234.5.6", "Infinity"])
def test_unreadable_amounts_are_not_guessed(raw: bool | str | None) -> None:
    assert rc.to_cents(raw) is None


def test_date_formats() -> None:
    fmts = rc.CONFIG["date_formats"]
    expected = date(2026, 10, 5)
    for raw in ["2026-10-05", "05.10.2026", "05/10/2026", "2026-10-05T14:03:00"]:
        assert rc.parse_date(raw, fmts) == expected
    assert rc.parse_date(datetime(2026, 10, 5, 9, 30), fmts) == expected
    assert rc.parse_date("Oct 5th", fmts) is None


# --- Status cases on tiny hand-made inputs ----------------------------------
def order(
    no: str, total: float | str, email: str = "a@example.com", when: str = "2026-10-01"
) -> rc.Record:
    return {"id": no, "date": when, "email": email, "total": total, "row": 0}


def pay(
    tx: str,
    ref: str,
    amount: str,
    kind: str = "payment",
    currency: str = "EUR",
    when: str = "2026-10-02",
) -> rc.Record:
    row: rc.Record = {"id": tx, "date": when, "reference": ref, "amount": amount}
    return row | {"currency": currency, "type": kind, "row": 0}


CRM: list[rc.Record] = [{"id": "C-1", "name": "anna becker", "email": " A@Example.com", "city": "Kiel", "row": 2}]


def numbered(rows: list[rc.Record]) -> list[rc.Record]:
    for n, row in enumerate(rows, start=2):
        row["row"] = n
    return rows


def run_small(
    orders: list[rc.Record],
    payments: list[rc.Record],
    customers: list[rc.Record] = CRM,
    **cfg: Any,
) -> dict[str, Any]:
    res = rc.reconcile(numbered(orders), numbered(payments), customers, dict(rc.CONFIG, **cfg))
    assert res["orders_once"] and res["payments_once"]
    return res


def status_of(res: dict[str, Any], order_no: int) -> str:
    status: str = next(r[-1] for r in res["ledger"] if r[1] == order_no)
    return status


def test_paid_with_one_payment_and_customer_data_attached() -> None:
    res = run_small([order("SO-1001", 49.9)], [pay("T1", "#1001", "49.90")])
    row = res["ledger"][0]
    assert row[-1] == "paid" and res["exceptions"] == []
    assert row[3:7] == ["C-1", "Anna Becker", "a@example.com", "Kiel"]
    assert row[7:11] == [Decimal("49.90"), Decimal("49.90"), Decimal("0.00"), 1]


def test_paid_with_two_payments() -> None:
    res = run_small(
        [order("SO-1001", 100)], [pay("T1", "1001", "60.00"), pay("T2", "SO-1001", "40")]
    )
    assert status_of(res, 1001) == "paid"
    assert res["ledger"][0][11] == "T1, T2"


def test_unpaid_is_a_status_not_an_exception() -> None:
    res = run_small([order("SO-1001", 10)], [])
    assert status_of(res, 1001) == "unpaid" and res["exceptions"] == []


def test_underpaid_and_overpaid_are_exceptions_with_the_exact_difference() -> None:
    orders = [order("SO-1001", 100), order("SO-1002", 100)]
    res = run_small(
        orders, [pay("T1", "1001", "60"), pay("T2", "1002", "100"), pay("T3", "1002", "5")]
    )
    assert status_of(res, 1001) == "underpaid" and status_of(res, 1002) == "overpaid"
    assert [(e[1], e[2], e[3]) for e in res["exceptions"]] == [
        ("SO-1001", "underpaid by EUR 40.00", Decimal("-40.00")),
        ("SO-1002", "overpaid by EUR 5.00", Decimal("5.00")),
    ]


@pytest.mark.parametrize("refund_amount", ["-30.00", "30.00"])
def test_full_refund_is_refunded_whatever_the_sign(refund_amount: str) -> None:
    payments = [pay("T1", "1001", "30.00"), pay("T2", "1001", refund_amount, kind="refund")]
    res = run_small([order("SO-1001", 30)], payments)
    assert status_of(res, 1001) == "refunded" and res["exceptions"] == []


def test_partial_refund_is_checked_like_any_payment() -> None:
    payments = [pay("T1", "1001", "30.00"), pay("T2", "1001", "-10.00", kind="refund")]
    assert status_of(run_small([order("SO-1001", 30)], payments), 1001) == "underpaid"


def test_amount_tolerance_defaults_to_zero_cents() -> None:
    orders, payments = [order("SO-1001", 49.9)], [pay("T1", "1001", "49.87")]
    assert rc.CONFIG["amount_tolerance_cents"] == 0
    assert status_of(run_small(orders, payments), 1001) == "underpaid"
    assert status_of(run_small(orders, payments, amount_tolerance_cents=3), 1001) == "paid"
    assert status_of(run_small(orders, payments, amount_tolerance_cents=2), 1001) == "underpaid"


@pytest.mark.parametrize(
    ("payment", "reason"),
    [
        (pay("T2", "#9999", "10"), "no reconciled order 9999"),
        (pay("T2", "see e-mail", "10"), "is not an order number"),
        (pay("T1", "1001", "10"), "transaction ID T1 already counted"),
        (pay("", "1001", "10"), "transaction ID missing"),
        (pay("T2", "1001", "ten"), "amount not readable"),
        (pay("T2", "1001", "10", currency="USD"), "currency is 'USD', expected EUR"),
    ],
)
def test_payments_without_a_rule_go_to_exceptions(payment: rc.Record, reason: str) -> None:
    res = run_small([order("SO-1001", 10)], [pay("T1", "1001", "10"), payment])
    assert status_of(res, 1001) == "paid"
    assert res["counts"]["payments_linked"] == 1 and res["counts"]["payments_not_linked"] == 1
    [exc] = res["exceptions"]
    assert exc[0] == "payment not linked" and reason in exc[2]


def test_duplicate_or_unreadable_order_numbers_are_not_reconciled() -> None:
    orders = [order("SO-1001", 10), order("1001", 10), order("SO-ABC", 5), order("SO-1002", "n/a")]
    res = run_small(orders, [pay("T1", "1001", "10")])
    assert res["ledger"] == [] and res["counts"]["orders_not_reconciled"] == 4
    reasons = [e[2] for e in res["exceptions"]]
    assert reasons[:2] == ["order number 1001 appears 2 times"] * 2
    assert reasons[2:4] == ["order number not readable", "total not readable: 'n/a'"]
    assert "no reconciled order 1001" in reasons[4]


def test_customer_not_in_crm_and_unknown_dates_are_flagged() -> None:
    orders = [order("SO-1001", 10, email="b@example.com", when="1st Oct")]
    res = run_small(orders, [pay("T1", "1001", "10", when="yesterday")])
    assert status_of(res, 1001) == "paid"
    kinds = sorted(e[0] for e in res["exceptions"])
    assert kinds == ["date not recognised", "date not recognised", "order needs decision"]
    assert res["ledger"][0][3:7] == [None] * 4


def test_crm_duplicates_merge_into_lowest_id_and_fill_empty_fields() -> None:
    customers: list[rc.Record] = [
        {"id": "C-0007", "name": "ANNA BECKER", "email": "A@example.com ", "city": None, "row": 2},
        {"id": "C-0002", "name": "", "email": " a@EXAMPLE.com", "city": None, "row": 3},
        {"id": "C-0009", "name": "Anna B.", "email": "a@example.com", "city": "Kiel", "row": 4},
        {"id": "C-0010", "name": "No Mail", "email": "  ", "city": "Kiel", "row": 5},
    ]
    res = run_small([order("SO-1001", 10)], [pay("T1", "1001", "10")], customers)
    assert res["ledger"][0][3:7] == ["C-0002", "Anna Becker", "a@example.com", "Kiel"]
    assert [d[1] for d in res["duplicates"]] == ["C-0002", "C-0007", "C-0009"]
    assert [d[5] for d in res["duplicates"]] == ["kept", "merged into C-0002", "merged into C-0002"]
    assert res["exceptions"][0][:3] == ["customer record", "C-0010", "CRM row has no e-mail"]


@pytest.mark.parametrize("kind", ["chargeback", "fee", "payout", ""])
def test_payment_types_other_than_payment_or_refund_are_not_counted(kind: str) -> None:
    res = run_small([order("SO-1001", 10)], [pay("T1", "1001", "10.00", kind=kind)])
    assert status_of(res, 1001) == "unpaid" and res["counts"]["payments_linked"] == 0
    [exc] = res["exceptions"]
    assert exc[0] == "payment not linked" and "is not one of payment, refund" in exc[2]


def test_lowest_customer_id_is_compared_as_a_number() -> None:
    customers = [
        {"id": "C-10", "name": "Anna A", "email": "a@example.com", "city": "Kiel", "row": 2},
        {"id": "C-9", "name": "Anna B", "email": "a@example.com", "city": "Kiel", "row": 3},
    ]
    res = run_small([order("SO-1001", 10)], [pay("T1", "1001", "10")], customers)
    assert res["ledger"][0][3:5] == ["C-9", "Anna B"]
    assert rc.natural_key("C-9") < rc.natural_key("C-10") < rc.natural_key("c-100")


def test_text_that_looks_like_a_formula_is_stored_as_text(tmp_path: Path) -> None:
    customers: list[rc.Record] = [{"id": "C-1", "name": "=HYPERLINK(1)", "email": "a@example.com"} | {"row": 2}]
    customers[0]["city"] = "@Kiel"
    res = run_small([order("SO-1001", 10)], [pay("-T1", "1001", "10")], customers)
    rc.write_outputs(res, rc.CONFIG, tmp_path, ["o", "p", "c"])
    ws = load_workbook(tmp_path / "reconciliation.xlsx")["orders_reconciled"]
    cells = {c.value: c.data_type for c in ws[2]}
    assert cells["=Hyperlink(1)"] == cells["@Kiel"] == cells["-T1"] == "s"
    wb = Workbook()
    rc.add_sheet(wb, "t", ["h"], [[v] for v in ["=1+1", "+1", "-1", "@A1", "\tx", "\rx"]])
    wb.save(tmp_path / "t.xlsx")
    column = list(load_workbook(tmp_path / "t.xlsx")["t"].iter_rows(min_row=2))
    assert [row[0].data_type for row in column] == ["s"] * 6
    assert column[0][0].value == "=1+1"


def test_csv_in_another_encoding_stops_with_a_clear_message(tmp_path: Path) -> None:
    path = tmp_path / "customers.csv"
    path.write_bytes(
        "Customer ID,Name,E-Mail,City\nC-1,Jörg Müller,j@example.com,Köln\n".encode("cp1252")
    )
    columns = rc.CONFIG["customers_columns"]
    with pytest.raises(SystemExit, match="Set 'csv_encoding' in CONFIG"):
        rc.read_table(path, columns)
    assert rc.read_table(path, columns, encoding="cp1252")[0]["name"] == "Jörg Müller"


def test_workbook_open_in_excel_gives_a_clear_message(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def locked(self: Workbook, filename: Path) -> Never:
        raise PermissionError(13, "Permission denied")

    monkeypatch.setattr(Workbook, "save", locked)
    with pytest.raises(SystemExit, match="Close the workbook and run again") as error:
        run(tmp_path / "out")
    assert error.value.code != 0


def test_output_check_catches_a_missing_or_doubled_id() -> None:
    orders, payments = numbered([order("SO-1001", 10)]), numbered([pay("T1", "1001", "10")])
    res = rc.reconcile(orders, payments, CRM)
    ledger = [list(r) for r in res["ledger"]]
    assert rc.appears_once(orders, payments, ledger, []) == {
        "orders_once": True,
        "payments_once": True,
    }
    ledger[0][11] = "T1, T1"
    assert rc.appears_once(orders, payments, ledger, [])["payments_once"] is False
    assert rc.appears_once(orders, payments, [], [])["orders_once"] is False


def test_missing_column_stops_with_a_clear_message(tmp_path: Path) -> None:
    bad = tmp_path / "payments.csv"
    bad.write_text("transaction_id,date,ref,amount,currency,type\n", encoding="utf-8")
    with pytest.raises(SystemExit, match="missing column"):
        rc.read_table(bad, rc.CONFIG["payments_columns"])


def test_output_folder_must_differ_from_input_folder() -> None:
    with pytest.raises(SystemExit):
        run(DATA)


# --- The sample files ---------------------------------------------------------
def test_sample_counts_per_status(sample: Sample) -> None:
    res, _ = sample
    counts = {status: len(rows) for status, rows in res["by_status"].items()}
    assert counts == {"paid": 187, "unpaid": 8, "underpaid": 3, "overpaid": 1, "refunded": 1}
    assert res["counts"] == {
        "orders_in": 200,
        "orders_reconciled": 200,
        "orders_not_reconciled": 0,
        "payments_in": 210,
        "payments_linked": 206,
        "payments_not_linked": 4,
        "customers_in": 150,
        "customers_unique": 143,
        "exceptions": 9,
    }
    assert len(res["duplicates"]) == 13 and len({d[0] for d in res["duplicates"]}) == 6


def test_every_order_and_payment_row_appears_exactly_once(sample: Sample) -> None:
    res, out = sample
    assert res["orders_once"] and res["payments_once"]
    book = sheet_values(out / "reconciliation.xlsx")
    order_ids = [r[0] for r in book["orders_reconciled"][1:]]
    with open(DATA / "payments.csv", newline="", encoding="utf-8") as handle:
        payment_rows = list(csv.DictReader(handle))
    shop_ids = [r[0] for r in sheet_values(DATA / "orders.xlsx")["Orders"][1:]]
    assert sorted(order_ids) == sorted(str(i) for i in shop_ids) and len(set(order_ids)) == 200
    linked = [t for r in book["orders_reconciled"][1:] if r[11] for t in r[11].split(", ")]
    unlinked = [r[2] for r in book["exceptions"][1:] if r[1] == "payment not linked"]
    assert len(linked) == len(set(linked)) == 206
    # The repeated export row has the same ID as a linked one; all 210 rows are covered.
    assert sorted(linked + unlinked) == sorted(r["transaction_id"] for r in payment_rows)
    summary = {r[0]: r[1] for r in book["summary"] if r[0]}
    assert summary["check: each order ID written exactly as often as in the input"] == "OK"
    assert summary["check: each transaction ID written as often as in the input"] == "OK"


def test_inputs_are_not_modified(tmp_path: Path) -> None:
    before = {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in INPUTS}
    run(tmp_path / "out")
    after = {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in INPUTS}
    assert before == after


def test_totals_are_exact_to_the_cent(sample: Sample) -> None:
    res, out = sample
    with open(DATA / "payments.csv", newline="", encoding="utf-8") as handle:
        csv_total = sum(Decimal(r["amount"]) for r in csv.DictReader(handle))
    orders = sheet_values(DATA / "orders.xlsx")["Orders"][1:]
    order_total = sum(Decimal(str(r[3]).replace(",", ".")) for r in orders)
    assert order_total == Decimal("25244.00") and csv_total == Decimal("24054.10")
    assert res["linked_cents"] == 2375920 and res["unlinked_cents"] == 29490
    assert res["linked_cents"] + res["unlinked_cents"] == csv_total * 100
    summary = {r[0]: r[1:] for r in sheet_values(out / "reconciliation.xlsx")["summary"] if r[0]}
    assert summary["orders total"][:3] == [200, 25244, 23759.2]
    assert summary["payment rows total"][0] == 210
    assert round(summary["payment rows total"][2] * 100) == 2405410
    in_cents = {
        k: [round(v * 100) for v in row[1:4]]
        for k, row in summary.items()
        if k.startswith("orders ")
    }
    for i in range(3):
        parts = sum(in_cents[f"orders {s}"][i] for s in rc.STATUSES)
        assert parts == in_cents["orders total"][i]


def test_sample_exceptions(sample: Sample) -> None:
    res, _ = sample
    assert [(e[0], e[1]) for e in res["exceptions"]] == [
        ("payment not linked", "TX-700036"),
        ("payment not linked", "TX-700099"),
        ("payment not linked", "TX-700150"),
        ("payment not linked", "TX-700167"),
        ("order needs decision", "SO-1058"),
        ("order needs decision", "SO-1077"),
        ("order needs decision", "SO-1131"),
        ("order needs decision", "SO-1164"),
        ("order needs decision", "SO-1190"),
    ]
    assert res["exceptions"][6][2] == "underpaid by EUR 0.03"


def test_tolerance_flag_accepts_the_cents_difference(tmp_path: Path) -> None:
    res = run(tmp_path / "out", "--tolerance-cents", "5")
    assert len(res["by_status"]["paid"]) == 188 and res["counts"]["exceptions"] == 8
    assert status_of(res, 1131) == "paid"


def test_workbook_layout(sample: Sample) -> None:
    _, out = sample
    wb = load_workbook(out / "reconciliation.xlsx")
    assert wb.sheetnames == SHEETS
    for ws in wb.worksheets:
        assert ws.freeze_panes == "A2" and ws["A1"].font.bold
    ledger = wb["orders_reconciled"]
    assert ledger["H2"].number_format == "#,##0.00" and isinstance(ledger["H2"].value, float)
    assert ledger["C2"].number_format == "yyyy-mm-dd"
    assert len(list(wb["rules"].iter_rows(min_row=2))) == len(rc.RULES)


def test_committed_sample_output_matches_a_fresh_run(sample: Sample) -> None:
    _, out = sample
    committed = HERE / "sample_output"
    assert sheet_values(committed / "reconciliation.xlsx") == sheet_values(
        out / "reconciliation.xlsx"
    )
    assert (committed / "REPORT.md").read_text("utf-8") == (out / "REPORT.md").read_text("utf-8")


def test_generator_reproduces_the_committed_inputs(tmp_path: Path) -> None:
    make_sample_data.build(tmp_path)
    assert (tmp_path / "payments.csv").read_bytes() == (DATA / "payments.csv").read_bytes()
    for name in ("orders.xlsx", "customers.xlsx"):
        assert sheet_values(tmp_path / name) == sheet_values(DATA / name)


def test_sample_data_is_synthetic() -> None:
    emails = [r[2] for r in sheet_values(DATA / "customers.xlsx")["Customers"][1:]]
    emails += [r[2] for r in sheet_values(DATA / "orders.xlsx")["Orders"][1:]]
    assert all(rc.norm_email(e).endswith("@example.com") for e in emails)


# --- Every number quoted in the README ---------------------------------------
def readme_claims(res: dict[str, Any], tolerant: dict[str, Any]) -> list[str]:
    n, by = res["counts"], {k: len(v) for k, v in res["by_status"].items()}
    reasons = [e[2] for e in res["exceptions"]]
    summary = {r[0]: r for r in rc.summary_rows(res) if r}
    money = {k: [f"{v:,.2f}" for v in r[2:4] if v is not None] for k, r in summary.items()}
    smallest = min((e for e in res["exceptions"] if "underpaid" in e[2]), key=lambda e: -e[3])
    no_customer = sum("not in CRM" in r for r in reasons)
    return [
        f"{n['orders_in']} orders and {n['payments_in']} payment rows reconciled",
        f"{n['exceptions']} exceptions for a person to decide",
        (f"{n['orders_in']} order rows, {n['payments_in']} payment rows and "
        f"{n['customers_in']} CRM rows"),
        (f"{by['paid']} paid, {by['unpaid']} unpaid, {by['underpaid']} underpaid, "
        f"{by['overpaid']} overpaid, {by['refunded']} refunded"),
        (f"{n['payments_linked']} payment rows linked to an order, "
        f"{n['payments_not_linked']} not linked"),
        f"{sum('no reconciled order' in r for r in reasons)} point to order numbers that do not",
        f"{sum('not an order number' in r for r in reasons)} carries an invoice number",
        f"{sum('already counted' in r for r in reasons)} is a repeated export row",
        (f"the {n['payments_not_linked']} payments above, {by['underpaid']} underpaid orders, "
        f"{by['overpaid']} overpaid order (paid twice) and {no_customer} order whose customer"),
        f"{smallest[1]}, is EUR {-smallest[3]} short",
        f"default tolerance of {rc.CONFIG['amount_tolerance_cents']} cents",
        (f"`--tolerance-cents 5` gives {len(tolerant['by_status']['paid'])} paid and "
        f"{tolerant['counts']['exceptions']} exceptions"),
        (f"the {n['customers_in']} CRM rows are {n['customers_unique']} customers; "
        f"{len({d[0] for d in res['duplicates']})} customers had more than one record "
        f"({len(res['duplicates'])} rows)"),
        f"order totals EUR {money['orders total'][0]}",
        f"linked payments EUR {money['orders total'][1]}",
        f"payments not linked EUR {money['payment rows not linked (exceptions)'][0]}",
        f"all payment rows together EUR {money['payment rows total'][0]}",
        f"{n['orders_in']} Bestellungen und {n['payments_in']} Zahlungszeilen",
        f"{n['exceptions']} Ausnahmen",
    ]


def test_every_number_in_the_readme_is_reproduced(sample: Sample, tmp_path: Path) -> None:
    res, _ = sample
    tolerant = run(tmp_path / "out", "--tolerance-cents", "5")
    words = " ".join(
        (HERE / name).read_text("utf-8") for name in ("README.md", "README.de.md")
    ).split()
    text = " ".join(words)
    claims = readme_claims(res, tolerant)
    for claim in claims:
        assert claim in text, claim
    # Every number in the headline, Results and German summary must sit inside a claim above.
    covered: set[int] = set()
    for claim in claims:
        for hit in re.finditer(re.escape(claim), text):
            covered.update(range(hit.start(), hit.end()))
    sections = [
        (0, text.index("## The brief")),
        (text.index("## Results"), text.index("## Run it yourself")),
        (text.index("# Excel: Zusammenführen"), text.index("Die vollständige Beschreibung")),
    ]
    for start, end in sections:
        for found in re.finditer(r"\d[\d,.]*\d|\d", text[start:end]):
            span = range(start + found.start(), start + found.end())
            assert set(span) <= covered, found.group()
