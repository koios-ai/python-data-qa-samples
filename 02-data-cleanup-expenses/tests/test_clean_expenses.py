"""Tests for the expense cleanup sample. Run with: python -m pytest -q"""

from __future__ import annotations

import csv
import hashlib
import io
import re
import zipfile
from datetime import date, datetime, time
from decimal import Decimal, localcontext
from pathlib import Path
from typing import Any, TypedDict

import pytest
from openpyxl import Workbook, load_workbook
from openpyxl.cell import Cell

import clean_expenses as ce
import make_raw_workbook as mk

ROOT = Path(__file__).resolve().parents[1]
RAW = ROOT / "data" / "expenses_raw.xlsx"
SAMPLE = ROOT / "sample_output"
README = ROOT / "README.md"

# Every number quoted in README.md, with the value the code must reproduce.
FACTS: dict[str, Any] = {
    "sheet_rows": 484,
    "blank_rows": 11,
    "data_rows": 473,
    "clean_rows": 436,
    "duplicates_removed": 18,
    "held_for_review": 19,
    "change_log_entries": 1001,
    "clean_total": "314,573.94",
    "duplicate_total": "19,110.35",
    "ids_restored": 99,
    "ids_from_numbers": 80,
    "ids_short_text": 19,
    "rules": 8,
    "max_rows": 20_000,
    "conflicting_id_rows": 6,
    "test_count": 88,
}

GOOD = ("00417", "05.03.2026", "Fernwald Bürobedarf GmbH", "Office Supplies", "12,50")


def raw(*changes: tuple[int, object], note: object = None) -> tuple[Any, ...]:
    """A valid raw row; pass (index, value) pairs to change single cells."""
    values: list[object] = [*GOOD, note]
    for index, value in changes:
        values[index] = value
    return tuple(values)


def reason(row: tuple[Any, ...]) -> str:
    result = ce.clean_rows([row])
    assert result["summary"]["held_for_review"] == 1
    held: ce.Row = result["review"][0]
    return held.reason


class DemoRun(TypedDict):
    result: dict[str, Any]
    out: Path
    before: str


@pytest.fixture(scope="module")
def run(tmp_path_factory: pytest.TempPathFactory) -> DemoRun:
    """One fresh run of the demo command into a temporary folder."""
    out = tmp_path_factory.mktemp("run") / "out"
    before = hashlib.sha256(RAW.read_bytes()).hexdigest()
    result = ce.write_outputs(RAW, out)
    return {"result": result, "out": out, "before": before}


def summary_sheet(run: DemoRun) -> dict[str, Any]:
    sheet = load_workbook(run["out"] / "expenses_clean.xlsx")["summary"]
    return {str(row[0]): row[1] for row in sheet.iter_rows(min_row=2, values_only=True)}


def members(path: Path) -> dict[str, bytes]:
    with zipfile.ZipFile(path) as archive:
        return {name: archive.read(name) for name in archive.namelist()}


def assert_same_workbook(fresh: Path, committed: Path) -> None:
    """Compare xlsx files member by member and name the members that differ."""
    a, b = members(fresh), members(committed)
    assert sorted(a) == sorted(b)
    assert [name for name in a if a[name] != b[name]] == []


# ---------------------------------------------------------------- the rules
def test_rules_are_configured_in_one_place_and_at_most_eight() -> None:
    assert list(ce.RULE_TEXT) == [f"R{n}" for n in range(1, 9)]
    assert len(ce.RULE_TEXT) == FACTS["rules"]
    assert ce.RULES["max_rows"] == FACTS["max_rows"]


def test_r1_whitespace_and_non_breaking_spaces_are_collapsed() -> None:
    clean, changes = ce.normalize(raw((2, " Fernwald\xa0Bürobedarf   GmbH "), note="  Team   lunch "))
    assert clean["supplier"] == "Fernwald Bürobedarf GmbH"
    assert clean["note"] == "Team lunch"
    assert {c[0]: c[3] for c in changes}["Supplier"] == ["R1"]


FORMULA_TEXTS = [
    "=SUM(A1:A9)",
    "+1",
    "-2+3+cmd|' /C calc'!A0",
    "@cmd",
    " =1+1",
    "\t=1+1",
    "\r=1+1",
]


@pytest.mark.parametrize("text", FORMULA_TEXTS)
@pytest.mark.parametrize("column", [2, 3, 5])  # Supplier, Category, Note
def test_r1_formula_like_text_is_held_not_written(text: str, column: int) -> None:
    assert reason(raw((column, text))) == "formula_like_text"


def test_r1_formula_guard_keeps_csv_free_of_formula_starts(tmp_path: Path) -> None:
    rows = [raw((0, f"{n:05d}"), note=text) for n, text in enumerate(FORMULA_TEXTS)]
    rows.append(raw((0, "00099"), (4, "-45,00"), note="refund - March"))
    result = ce.clean_rows(rows)
    assert len(result["review"]) == len(FORMULA_TEXTS)
    assert [r.clean["amount"] for r in result["clean"]] == [-4500]  # amounts OK
    lines = list(csv.reader(io.StringIO(ce.csv_text(result))))[1:]
    assert [line[5] for line in lines] == ["refund - March"]
    for line in lines:
        assert not any(line[i].startswith(ce.FORMULA_STARTS) for i in (2, 3, 5))


def test_r2_blank_rows_are_skipped_and_logged() -> None:
    result = ce.clean_rows([raw(), (None,) * 6, ("", " ", None), ()])
    s = result["summary"]
    assert (s["blank_rows"], s["data_rows"], s["clean_rows"]) == (3, 1, 1)
    assert [e[4] for e in result["change_log"] if e[4] == "R2"] == ["R2"] * 3


@pytest.mark.parametrize(
    ("value", "expected"),
    [(417, "00417"), (417.0, "00417"), ("417", "00417"), (" 00417 ", "00417")],
)
def test_r3_leading_zero_ids_are_restored_as_text(value: float | int | str, expected: str) -> None:
    assert ce.normalize(raw((0, value)))[0]["entry_id"] == expected


@pytest.mark.parametrize(
    ("value", "code"),
    [
        ("A-0417", "invalid_id"),
        (123456, "invalid_id"),
        (417.5, "invalid_id"),
        (None, "missing_id"),
        ("  ", "missing_id"),
        (True, "invalid_id"),
    ],
)
def test_r3_invalid_ids_are_held(value: bool | float | int | str | None, code: str) -> None:
    assert reason(raw((0, value))) == code


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("2026-03-05", date(2026, 3, 5)),
        ("05.03.2026", date(2026, 3, 5)),
        ("5.3.2026 ", date(2026, 3, 5)),
        (datetime.combine(date(2026, 3, 5), time()), date(2026, 3, 5)),
    ],
)
def test_r4_agreed_date_formats(value: object, expected: date) -> None:
    assert ce.normalize(raw((1, value)))[0]["date"] == expected


@pytest.mark.parametrize(
    ("value", "code"),
    [
        ("31.04.2026", "invalid_date"),
        ("2026-02-30", "invalid_date"),
        ("03/04/2026", "date_format_unclear"),
        ("March 5", "date_format_unclear"),
        (46085, "date_stored_as_number"),
        (None, "missing_date"),
    ],
)
def test_r4_dates_are_never_guessed(value: int | str | None, code: str) -> None:
    assert reason(raw((1, value))) == code


def test_r4_number_date_message_shows_excel_reading_without_applying_it() -> None:
    result = ce.clean_rows([raw((1, 46085))])
    assert "2026-03-04" in result["review"][0].message
    assert result["review"][0].raw[1] == 46085


@pytest.mark.parametrize(
    ("value", "cents"),
    [
        ("1.234,56", 123456),
        ("12,5", 1250),
        ("589,48 €", 58948),
        ("EUR 12,50", 1250),
        ("1,234.56", 123456),
        ("1234.56", 123456),
        (12.3, 1230),
        (120, 12000),
        ("-45,00", -4500),
        ("0,00", 0),
        ("1.250.000", 125000000),
        ("1,250,000", 125000000),
    ],
)
def test_r5_amount_formats_become_exact_cents(value: float | int | str, cents: int) -> None:
    assert ce.normalize(raw((4, value)))[0]["amount"] == cents


@pytest.mark.parametrize(
    ("value", "code"),
    [
        ("1.250", "amount_ambiguous"),
        ("1,250", "amount_ambiguous"),
        ("n/a", "amount_not_a_number"),
        (12.345, "amount_too_many_decimals"),
        ("0,125", "amount_too_many_decimals"),
        ("12.3456", "amount_too_many_decimals"),
        ("", "missing_amount"),
    ],
)
def test_r5_unclear_amounts_are_held(value: float | str, code: str) -> None:
    assert reason(raw((4, value))) == code


def test_r6_categories_match_case_insensitively_with_aliases() -> None:
    assert ce.normalize(raw((3, "  office   SUPPLIES ")))[0]["category"] == ("Office Supplies")
    assert ce.normalize(raw((3, "Reisekosten")))[0]["category"] == "Travel"
    assert reason(raw((3, "Misc"))) == "unknown_category"


def test_r7_supplier_typo_is_held_with_a_hint_but_not_changed() -> None:
    result = ce.clean_rows([raw((2, "Fernwald Burobedarf GmbH"))])
    held = result["review"][0]
    assert held.reason == "unknown_supplier"
    assert "Did you mean 'Fernwald Bürobedarf GmbH'" in held.message
    assert held.raw[2] == "Fernwald Burobedarf GmbH"
    assert ce.normalize(raw((2, "FERNWALD BÜROBEDARF GMBH")))[0]["supplier"] == ("Fernwald Bürobedarf GmbH")


def test_r8_rows_identical_after_cleaning_are_duplicates() -> None:
    result = ce.clean_rows([raw(), raw((0, 417), (1, "2026-03-05"), (4, 12.5))])
    s = result["summary"]
    assert (s["clean_rows"], s["duplicates_removed"]) == (1, 1)
    assert result["change_log"][-1][1:] == (
        "(whole row)",
        "duplicate of row 2",
        "(removed)",
        "R8",
    )
    assert s["duplicate_total_cents"] == 1250


def test_r8_conflicting_ids_hold_every_version_and_name_the_column() -> None:
    result = ce.clean_rows([raw(), raw(), raw((4, "13,00"))])
    assert result["clean"] == []
    assert [r.reason for r in result["review"]] == ["conflicting_id"] * 3
    assert "different Amount (EUR)" in result["review"][0].message


def test_r8_an_invalid_version_holds_the_valid_versions_too() -> None:
    result = ce.clean_rows([raw(), raw((1, "30.02.2026"))])
    assert result["clean"] == []
    assert {r.reason for r in result["review"]} == {"invalid_date", "id_has_held_row"}


# ------------------------------------------------- accounting and exactness
def test_every_source_row_is_accounted_for_exactly_once(run: DemoRun) -> None:
    result = run["result"]
    places = (
        [r.source_row for r in result["clean"]]
        + [r.source_row for r in result["review"]]
        + [e[0] for e in result["change_log"] if e[4] in ("R2", "R8")]
    )
    assert sorted(places) == list(range(2, FACTS["sheet_rows"] + 2))


def test_reconciliation_invariant(run: DemoRun) -> None:
    s = run["result"]["summary"]
    assert s["data_rows"] == s["clean_rows"] + s["duplicates_removed"] + (s["held_for_review"])
    assert s["sheet_rows"] == s["data_rows"] + s["blank_rows"]
    summary = summary_sheet(run)
    assert summary["Reconciliation"] == "473 in = 436 clean + 18 duplicates + 19 review (OK)"


def test_totals_are_exact_cents_and_match_the_csv(run: DemoRun) -> None:
    s = run["result"]["summary"]
    text = (run["out"] / "expenses_clean.csv").read_text(encoding="utf-8-sig")
    rows = list(csv.DictReader(io.StringIO(text)))
    assert sum(Decimal(r["Amount (EUR)"]) for r in rows) == Decimal(ce.cents_to_text(s["clean_total_cents"]))
    assert sum(s["category_totals_cents"].values()) == s["clean_total_cents"]


def test_totals_do_not_depend_on_decimal_precision() -> None:
    rows = [raw((4, "1234567890123456789012345678,91")), raw((0, "2"), (4, "0,09"))]
    for precision in (6, 28, 60):
        with localcontext() as context:
            context.prec = precision
            cents = ce.clean_rows(rows)["summary"]["clean_total_cents"]
            assert ce.cents_to_text(cents) == "1234567890123456789012345679.00"
            assert ce.to_decimal(cents) == Decimal("1234567890123456789012345679.00")


def test_row_limit_is_enforced(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setitem(ce.RULES, "max_rows", 3)
    with pytest.raises(ValueError, match="row_limit_exceeded"):
        ce.clean_rows([raw()] * 4)
    workbook = Workbook()
    sheet = workbook.worksheets[0]
    sheet.title = "Expenses"
    sheet.append(ce.RULES["header"])
    for n in range(4):
        sheet.append([f"{n:05d}", *GOOD[1:]])
    source = tmp_path / "big.xlsx"
    workbook.save(source)
    with pytest.raises(ValueError, match="row_limit_exceeded"):
        ce.write_outputs(source, tmp_path / "out")
    assert not (tmp_path / "out").exists()


# ----------------------------------------------------- input and output files
def test_input_file_hash_is_unchanged(run: DemoRun) -> None:
    after = hashlib.sha256(RAW.read_bytes()).hexdigest()
    assert after == run["before"] == run["result"]["summary"]["input_sha256"]
    summary = summary_sheet(run)
    assert summary["Source SHA-256 (unchanged)"] == after


def test_input_workbook_is_reproducible_from_the_generator(tmp_path: Path) -> None:
    target = tmp_path / "expenses_raw.xlsx"
    mk.main([str(target)])
    assert_same_workbook(target, RAW)


def test_committed_sample_output_matches_a_fresh_run(run: DemoRun) -> None:
    assert_same_workbook(run["out"] / "expenses_clean.xlsx", SAMPLE / "expenses_clean.xlsx")
    for name in ("expenses_clean.csv", "REPORT.md"):
        assert (run["out"] / name).read_bytes() == (SAMPLE / name).read_bytes()


def test_leading_zero_ids_survive_in_xlsx_and_csv(run: DemoRun) -> None:
    sheet = load_workbook(run["out"] / "expenses_clean.xlsx")["clean"]
    ids = [row[0] for row in sheet.iter_rows(min_row=2)]
    assert all(c.data_type == "s" and re.fullmatch(r"\d{5}", str(c.value)) for c in ids)
    assert any(str(c.value).startswith("00") for c in ids)
    text = (run["out"] / "expenses_clean.csv").read_text(encoding="utf-8-sig")
    csv_ids = [r["Entry ID"] for r in csv.DictReader(io.StringIO(text))]
    assert csv_ids == [c.value for c in ids]
    summary = run["result"]["summary"]
    assert summary["rule_counts"]["R3"] == FACTS["ids_restored"]
    assert summary["ids_from_numbers"] == FACTS["ids_from_numbers"]
    short_text = [
        e for e in run["result"]["change_log"] if e[1] == "Entry ID" and "R3" in e[4] and not e[2].endswith("(number)")
    ]
    assert all(re.fullmatch(r'"\d{1,4}"', e[2]) for e in short_text)
    assert len(short_text) == FACTS["ids_short_text"]
    assert FACTS["ids_from_numbers"] + FACTS["ids_short_text"] == FACTS["ids_restored"]


def test_workbook_sheets_and_formatting(run: DemoRun) -> None:
    workbook = load_workbook(run["out"] / "expenses_clean.xlsx")
    assert workbook.sheetnames == ["clean", "needs_review", "change_log", "summary"]
    clean = workbook["clean"]
    assert [c.value for c in clean[1]] == [*ce.RULES["header"], "Source row"]
    assert all(c.font.bold for c in clean[1])
    for sheet in workbook:
        assert sheet.freeze_panes == "A2"
        assert all(d.width >= 8 for d in sheet.column_dimensions.values())
    first = clean[2]
    assert isinstance(first[1], Cell) and first[1].is_date
    assert first[1].number_format == "yyyy-mm-dd"
    assert first[4].data_type == "n" and first[4].number_format == "#,##0.00"
    log = workbook["change_log"]
    assert [c.value for c in log[1]] == ["Row", "Column", "Before", "After", "Rule"]
    assert log.max_row - 1 == FACTS["change_log_entries"]


def test_review_sheet_keeps_original_values_as_text(run: DemoRun) -> None:
    sheet = load_workbook(run["out"] / "expenses_clean.xlsx")["needs_review"]
    rows = list(sheet.iter_rows(min_row=2))
    assert len(rows) == FACTS["held_for_review"]
    notes = [r[8] for r in rows if r[1].value == "formula_like_text"]
    assert notes[0].value == "=SUM(E2:E9)" and notes[0].data_type == "s"
    assert all(r[2].value for r in rows)  # every held row has a question


def test_wrong_header_creates_no_output(tmp_path: Path) -> None:
    workbook = Workbook()
    workbook.worksheets[0].title = "Expenses"
    workbook.worksheets[0].append(["Amount", "Entry ID"])
    source = tmp_path / "wrong.xlsx"
    workbook.save(source)
    with pytest.raises(ValueError, match="unexpected_header"):
        ce.write_outputs(source, tmp_path / "out")
    assert not (tmp_path / "out").exists()


def test_refuses_to_write_next_to_input_or_over_other_files(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="must differ"):
        ce.write_outputs(RAW, RAW.parent)
    (tmp_path / "keep.txt").write_text("client file")
    with pytest.raises(ValueError, match="other files"):
        ce.write_outputs(RAW, tmp_path)
    assert (tmp_path / "keep.txt").read_text() == "client file"


def test_cli_prints_the_reconciliation(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert ce.main([str(RAW), str(tmp_path / "out")]) == 0
    printed = capsys.readouterr().out
    assert "473 in = 436 clean + 18 duplicates + 19 review (OK)" in printed
    assert "Clean total EUR:     314,573.94" in printed


# ------------------------------------------------------ published numbers
def test_summary_matches_published_facts(run: DemoRun) -> None:
    s = run["result"]["summary"]
    for key in (
        "sheet_rows",
        "blank_rows",
        "data_rows",
        "clean_rows",
        "duplicates_removed",
        "held_for_review",
        "change_log_entries",
    ):
        assert s[key] == FACTS[key], key
    assert ce.euro(s["clean_total_cents"]) == FACTS["clean_total"]
    assert ce.euro(s["duplicate_total_cents"]) == FACTS["duplicate_total"]
    assert s["review_reasons"]["conflicting_id"] == FACTS["conflicting_id_rows"]


# Rule examples quoted in the README; each one is exercised by a rule test above.
RULE_EXAMPLES = {
    "1",
    "5",
    "2",
    "417",
    "00417",
    "2026-03-05",
    "05.03.2026",
    "1.250",
    "1,250",
}
NAMES = {"3.11", "256"}  # "Python 3.11", "SHA-256"


def published_tokens() -> set[str]:
    tokens = set(RULE_EXAMPLES | NAMES)
    for value in FACTS.values():
        if isinstance(value, int):
            tokens |= {str(value), f"{value:,}", f"{value:,}".replace(",", ".")}
        else:
            tokens |= {value, value.translate(str.maketrans(",.", ".,"))}
    return tokens


def quoted_numbers(markdown: str) -> set[str]:
    prose = re.sub(r"```.*?```", "", markdown, flags=re.DOTALL)
    prose = re.sub(r"\bR[1-8]\b", "", prose)  # rule IDs are labels, not numbers
    return set(re.findall(r"\d(?:[\d.,-]*\d)?", prose))


def test_rule_examples_quoted_in_readme_behave_as_stated() -> None:
    assert ce.RULES["id_digits"] == 5
    assert ce.normalize(raw((0, "417")))[0]["entry_id"] == "00417"
    assert ce.normalize(raw((0, "7")))[0]["entry_id"] == "00007"  # 1 to 5 digits
    assert reason(raw((0, "123456"))) == "invalid_id"
    assert ce.normalize(raw((1, "2026-03-05")))[0]["date"] == date(2026, 3, 5)
    assert ce.normalize(raw((1, "05.03.2026")))[0]["date"] == date(2026, 3, 5)
    assert reason(raw((4, "1.250"))) == reason(raw((4, "1,250"))) == "amount_ambiguous"
    assert reason(raw((4, "1,005"))) == "amount_ambiguous"
    assert reason(raw((4, "1.005"))) == "amount_ambiguous"


def test_every_number_in_readme_and_report_is_a_published_fact() -> None:
    readme = README.read_text(encoding="utf-8")
    quoted = quoted_numbers(readme)
    results = quoted_numbers(readme.split("## Results")[1].split("\n## ")[0])
    assert {"484", "436", "19", "314,573.94"} <= results
    assert quoted <= published_tokens(), quoted - published_tokens()
    assert f"{FACTS['test_count']} passed" in readme
    report = (SAMPLE / "REPORT.md").read_text(encoding="utf-8")
    for key in (
        "sheet_rows",
        "clean_rows",
        "duplicates_removed",
        "blank_rows",
        "held_for_review",
        "change_log_entries",
        "clean_total",
        "duplicate_total",
    ):
        assert str(FACTS[key]) in report, key


def test_readme_test_count_matches_collected_tests(request: pytest.FixtureRequest) -> None:
    if request.config.option.keyword:
        pytest.skip("test selection active; count only checked on a full run")
    markexpr = (request.config.option.markexpr or "").strip()
    if markexpr and markexpr != "not external":
        pytest.skip("marker filter active; count only checked on a full run")
    if getattr(request.config.option, "deselect", None):
        pytest.skip("deselection active; count only checked on a full run")
    if any("::" in arg for arg in request.config.args):
        pytest.skip("single test selected")
    sample_tests = Path(__file__).resolve().parent
    sample_items = [item for item in request.session.items if Path(item.path).resolve().is_relative_to(sample_tests)]
    assert len(sample_items) == FACTS["test_count"]
