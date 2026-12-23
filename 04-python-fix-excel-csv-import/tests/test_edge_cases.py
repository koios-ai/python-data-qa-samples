"""Edge cases of the fixed script: amounts, delimiters, encodings, bad input."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest
from helpers import AFTER, after, run


def write(tmp_path: Path, text: str, encoding: str = "utf-8", name: str = "in.csv") -> Path:
    path = tmp_path / name
    path.write_bytes(text.replace("\n", "\r\n").encode(encoding))
    return path


@pytest.mark.parametrize(
    ("raw", "mode", "expected"),
    [
        ("1.234,56", "auto", "1234.56"),
        ("1,234.56", "auto", "1234.56"),
        ("1.234.567", "auto", "1234567"),
        ("1,234,567", "auto", "1234567"),
        ("89,90", "auto", "89.90"),
        ("89.9", "auto", "89.9"),
        ("1250", "auto", "1250"),
        ("-12,50", "auto", "-12.50"),
        (" 1.234,56 € ", "auto", "1234.56"),
        ("1.234", "comma", "1234"),
        ("1.234", "dot", "1.234"),
        ("1,234", "dot", "1234"),
        ("1,234", "comma", "1.234"),
        ("1.234,56", "comma", "1234.56"),
        ("0.1", "dot", "0.1"),
        ("0,500", "auto", "0.500"),  # leading 0: cannot be a thousands group
        ("0.500", "auto", "0.500"),
    ],
)
def test_parse_amount_valid(raw: str, mode: str, expected: str) -> None:
    assert after.parse_amount(raw, mode) == Decimal(expected)


@pytest.mark.parametrize("raw", ["1.234", "1,234", "-1.500", "12.000"])
def test_auto_refuses_ambiguous_amounts(raw: str) -> None:
    with pytest.raises(ValueError, match="ambiguous amount"):
        after.parse_amount(raw, "auto")


@pytest.mark.parametrize(
    ("raw", "mode"),
    [
        ("1.234,56", "dot"),  # explicit rule does not match: reject, never misread
        ("1,234.56", "comma"),
        ("12.5", "comma"),
        ("1.23.4", "comma"),
        ("n/a", "auto"),
        ("", "auto"),
        ("12,", "auto"),
        ("1e3", "auto"),
        ("--5", "auto"),
    ],
)
def test_parse_amount_rejects(raw: str, mode: str) -> None:
    with pytest.raises(ValueError):
        after.parse_amount(raw, mode)


def test_decimal_sum_is_exact() -> None:
    assert sum([after.parse_amount("0.10"), after.parse_amount("0.20")]) == Decimal("0.30")
    assert 0.10 + 0.20 != 0.30  # why the original float total is not safe for money


@pytest.mark.parametrize(
    ("raw", "year_month"),
    [
        ("2026-04-03", "2026-04"),
        ("03.04.2026", "2026-04"),
        ("4/3/2026", "2026-04"),
        ("3.4.2026", "2026-04"),
    ],
)
def test_parse_date_formats(raw: str, year_month: str) -> None:
    assert f"{after.parse_date(raw):%Y-%m}" == year_month


@pytest.mark.parametrize("raw", ["28.13.2026", "13/25/2026", "2026/04", "03.04.26", ""])
def test_parse_date_rejects(raw: str) -> None:
    with pytest.raises(ValueError):
        after.parse_date(raw)


def test_quoted_field_containing_semicolons(tmp_path: Path) -> None:
    path = write(
        tmp_path,
        'date;category;amount\n03.04.2026;"Reisekosten; Bahn; Hamburg";"1.234,56"\n'
        "04.04.2026;Software;49\n",
    )
    result = after.monthly_totals(path)
    assert result.delimiter == ";"
    assert result.rejected == []
    assert result.totals[("2026-04", "Reisekosten; Bahn; Hamburg")] == Decimal("1234.56")


def test_empty_lines_and_excel_filler_rows_are_counted_not_rejected(tmp_path: Path) -> None:
    path = write(tmp_path, "date;category;amount\n\n03.04.2026;Miete;1250\n;;\n\n;;\n")
    result = after.monthly_totals(path)
    assert (result.accepted, result.blank, result.rejected) == (1, 4, [])


def test_wrong_field_count_is_rejected_with_line_number(tmp_path: Path) -> None:
    path = write(tmp_path, "date,category,amount\n2026-04-01,Miete,1250\n2026-04-02,Software\n")
    result = after.monthly_totals(path)
    assert [line for line, _ in result.rejected] == [3]
    assert "expected 3 fields, found 2" in result.rejected[0][1]


def test_empty_category_is_rejected(tmp_path: Path) -> None:
    path = write(tmp_path, "date,category,amount\n2026-04-01, ,1250\n")
    assert "empty category" in after.monthly_totals(path).rejected[0][1]


def test_tab_delimiter_and_header_case(tmp_path: Path) -> None:
    path = write(tmp_path, "Date\tCategory\tAmount\n2026-04-01\tMiete\t1250,00\n")
    result = after.monthly_totals(path)
    assert result.delimiter == "\t"
    assert result.totals == {("2026-04", "Miete"): Decimal("1250.00")}


def test_extra_columns_are_allowed(tmp_path: Path) -> None:
    path = write(tmp_path, "id;date;note;category;amount\n7;03.04.2026;x;Miete;1250\n")
    assert after.monthly_totals(path).totals == {("2026-04", "Miete"): Decimal("1250")}


def test_explicit_encoding_override(tmp_path: Path) -> None:
    # 'Œ' is 0x8C in cp1252 but 'Ś' in cp1250: auto-detect cannot know, the user can.
    path = write(tmp_path, "date;category;amount\n03.04.2026;Śląsk;10\n", encoding="cp1250")
    assert ("2026-04", "Œl¹sk") in after.monthly_totals(path).totals
    assert ("2026-04", "Śląsk") in after.monthly_totals(path, encoding="cp1250").totals


def test_explicit_wrong_encoding_is_a_file_error(tmp_path: Path) -> None:
    path = write(tmp_path, "date;category;amount\n03.04.2026;Bürobedarf;10\n", encoding="cp1252")
    with pytest.raises(after.InputError, match="cannot decode"):
        after.monthly_totals(path, encoding="utf-8")
    proc = run(AFTER, path, "--encoding", "no-such-codec")
    assert proc.returncode == 2
    assert "pass --encoding" in proc.stderr


def test_bytes_invalid_in_utf8_and_cp1252_exit_2(tmp_path: Path) -> None:
    path = tmp_path / "bad.csv"
    path.write_bytes(b"date,category,amount\r\n2026-04-01,\x81\xff,10\r\n")
    proc = run(AFTER, path)
    assert proc.returncode == 2
    assert proc.stdout == ""


def test_missing_column_exit_2(tmp_path: Path) -> None:
    path = write(tmp_path, "date,kategorie,amount\n2026-04-01,Miete,1250\n")
    proc = run(AFTER, path)
    assert proc.returncode == 2
    assert "no delimiter" in proc.stderr


def test_delimiter_override_with_missing_columns_exit_2(tmp_path: Path) -> None:
    path = write(tmp_path, "date,category,amount\n2026-04-01,Miete,1250\n")
    proc = run(AFTER, path, "--delimiter", "semicolon")
    assert proc.returncode == 2
    assert "missing column(s)" in proc.stderr


def test_delimiter_override_tab(tmp_path: Path) -> None:
    path = write(tmp_path, "date\tcategory\tamount\n2026-04-01\tMiete\t1250\n")
    proc = run(AFTER, path, "--delimiter", "tab")
    assert proc.returncode == 0
    assert "delimiter '\\t'" in proc.stderr


def test_empty_file_exit_2(tmp_path: Path) -> None:
    proc = run(AFTER, write(tmp_path, ""))
    assert proc.returncode == 2


def test_missing_file_exit_2(tmp_path: Path) -> None:
    proc = run(AFTER, tmp_path / "nope.csv")
    assert proc.returncode == 2
    assert proc.stderr.startswith("error:")


def test_refuses_to_overwrite_input(tmp_path: Path) -> None:
    path = write(tmp_path, "date,category,amount\n2026-04-01,Miete,1250\n")
    original = path.read_bytes()
    proc = run(AFTER, path, "--out", path)
    assert proc.returncode == 2
    assert path.read_bytes() == original


def test_input_file_is_never_modified(tmp_path: Path) -> None:
    path = write(tmp_path, "date;category;amount\n03.04.2026;Miete;1.250,00\n", "cp1252")
    original = path.read_bytes()
    assert run(AFTER, path, "--out", tmp_path / "out.csv").returncode == 0
    assert path.read_bytes() == original


def test_unterminated_quote_is_reported_not_swallowed(tmp_path: Path) -> None:
    path = write(tmp_path, 'date,category,amount\n2026-04-01,"Miete,1250\n2026-04-02,Software,49\n')
    result = after.monthly_totals(path)
    assert result.accepted == 0
    assert len(result.rejected) == 1


def test_documented_limit_slash_dates_are_us_month_first() -> None:
    # README "Limits": a UK-style 03/04/2026 (3 April) is read as 4 March.
    assert after.parse_date("03/04/2026") == date(2026, 3, 4)


@pytest.mark.parametrize(
    ("raw", "shown"),
    [("0.005", "0.01"), ("2.675", "2.68"), ("0.004", "0.00"), ("-0.005", "-0.01"), ("12", "12.00")],
)
def test_money_output_rounds_half_up(raw: str, shown: str) -> None:
    assert str(after.cents(Decimal(raw))) == shown


def test_cli_prints_half_up_cents(tmp_path: Path) -> None:
    path = write(tmp_path, "date,category,amount\n2026-04-01,Miete,0.005\n")
    out = tmp_path / "totals.csv"
    proc = run(AFTER, path, "--decimal", "dot", "--out", out)
    assert proc.returncode == 0
    assert proc.stdout.splitlines()[-1].split() == ["TOTAL", "0.01"]
    assert out.read_text(encoding="utf-8").splitlines()[-1] == "2026-04,Miete,0.01"


def test_rejected_rows_remove_stale_output_file(tmp_path: Path) -> None:
    good = write(tmp_path, "date,category,amount\n2026-04-01,Miete,1250\n", name="good.csv")
    bad = write(tmp_path, "date,category,amount\n2026-04-01,Miete,n/a\n", name="bad.csv")
    out = tmp_path / "totals.csv"
    assert run(AFTER, good, "--out", out).returncode == 0
    assert out.exists()
    proc = run(AFTER, bad, "--out", out)
    assert proc.returncode == 1
    assert not out.exists()  # yesterday's totals must not pass as today's
    assert "older copy removed" in proc.stderr


def test_successful_output_replaces_old_file_without_leftovers(tmp_path: Path) -> None:
    path = write(tmp_path, "date,category,amount\n2026-04-01,Miete,1250\n")
    out = tmp_path / "totals.csv"
    out.write_text("old content\n", encoding="utf-8")
    assert run(AFTER, path, "--out", out).returncode == 0
    assert out.read_text(encoding="utf-8").splitlines() == [
        "month,category,total",
        "2026-04,Miete,1250.00",
    ]
    assert sorted(p.name for p in tmp_path.iterdir()) == ["in.csv", "totals.csv"]
