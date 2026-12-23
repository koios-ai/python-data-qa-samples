"""The FIXED script (after/) gives the correct result on every fixture."""

from __future__ import annotations

import csv
from decimal import Decimal
from pathlib import Path

import pytest
from helpers import AFTER, BEFORE, after, before, by_month, fixture, printed_total, run

import make_fixtures

CLEAN = [(f, Decimal(f.expected_total)) for f in make_fixtures.FIXTURES if f.expected_total is not None]
CLEAN_NAMES = [f.name for f, _ in CLEAN]


@pytest.mark.parametrize(("spec", "expected_total"), CLEAN, ids=CLEAN_NAMES)
def test_after_correct_total_and_months(spec: make_fixtures.Fixture, expected_total: Decimal) -> None:
    result = after.monthly_totals(fixture(spec.name))
    assert result.rejected == []
    assert sum(result.totals.values()) == expected_total
    assert by_month(result.totals) == {m: Decimal(t) for m, t in spec.expected_months}


@pytest.mark.parametrize(("spec", "expected_total"), CLEAN, ids=CLEAN_NAMES)
def test_after_cli_exit_zero_and_writes_output(
    spec: make_fixtures.Fixture, expected_total: Decimal, tmp_path: Path
) -> None:
    out = tmp_path / "totals.csv"
    proc = run(AFTER, fixture(spec.name), "--out", out)
    assert proc.returncode == 0, proc.stderr
    assert printed_total(proc.stdout) == expected_total
    with out.open(encoding="utf-8", newline="") as handle:
        rows = list(csv.DictReader(handle))
    assert sum(Decimal(r["total"]) for r in rows) == expected_total


def test_after_output_format_unchanged_on_us_baseline(tmp_path: Path) -> None:
    old, new = tmp_path / "old.csv", tmp_path / "new.csv"
    source = fixture("00_us_baseline.csv")
    assert run(BEFORE, source, "--out", old).returncode == 0
    assert run(AFTER, source, "--out", new).returncode == 0
    assert old.read_bytes() == new.read_bytes()
    assert before.monthly_totals(source).keys() == after.monthly_totals(source).totals.keys()


def test_after_bom_is_removed_from_header() -> None:
    result = after.monthly_totals(fixture("01_excel_csv_utf8_bom.csv"))
    assert result.encoding == "utf-8 with BOM"
    assert result.totals[("2026-04", "Café catering")] == Decimal("145.50")


def test_after_cp1252_fallback_keeps_umlauts() -> None:
    result = after.monthly_totals(fixture("02_excel_de_cp1252.csv"))
    assert (result.encoding, result.delimiter) == ("cp1252", ";")
    assert result.totals[("2026-05", "Bürobedarf")] == Decimal("230.15")


def test_after_semicolon_delimiter_detected() -> None:
    result = after.monthly_totals(fixture("03_semicolon_utf8.csv"))
    assert (result.encoding, result.delimiter) == ("utf-8", ";")
    assert result.accepted == 4


def test_after_decimal_comma_counts_every_row() -> None:
    result = after.monthly_totals(fixture("04_decimal_comma.csv"))
    assert result.accepted == 10
    assert result.totals[("2026-04", "Hardware")] == Decimal("2480.00")
    assert sum(result.totals.values()) == Decimal("5790.25")


def test_after_german_dates_are_day_first() -> None:
    result = after.monthly_totals(fixture("05_german_dates.csv"))
    assert set(by_month(result.totals)) == {"2026-04", "2026-05"}
    assert by_month(result.totals)["2026-04"] == Decimal("1701.30")


def test_after_refuses_ambiguous_and_reports_line_numbers(tmp_path: Path) -> None:
    out = tmp_path / "totals.csv"
    proc = run(AFTER, fixture("06_ambiguous_and_bad_rows.csv"), "--out", out)
    assert proc.returncode == 1
    assert "line 3: rejected: ambiguous amount '1.500'" in proc.stderr
    assert "line 4: rejected: not an amount: 'n/a'" in proc.stderr
    assert "INCOMPLETE: 2 row(s) rejected" in proc.stdout
    assert printed_total(proc.stdout) == Decimal("1292.50")
    assert "empty lines skipped: 2" in proc.stderr
    assert not out.exists()


def test_after_decimal_comma_override_resolves_ambiguity() -> None:
    proc = run(AFTER, fixture("06_ambiguous_and_bad_rows.csv"), "--decimal", "comma")
    assert proc.returncode == 1  # the 'n/a' row still needs a human
    assert printed_total(proc.stdout) == Decimal("2792.50")
    assert "line 3" not in proc.stderr
    assert "line 4: rejected" in proc.stderr
