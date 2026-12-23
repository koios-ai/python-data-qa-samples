"""Each fixture reproduces the client's symptom on the ORIGINAL script (before/)."""

from __future__ import annotations

import csv
from decimal import Decimal

import pytest
from helpers import BEFORE, before, by_month, fixture, printed_total, run


def test_before_us_baseline_works() -> None:
    proc = run(BEFORE, fixture("00_us_baseline.csv"))
    assert proc.returncode == 0
    assert printed_total(proc.stdout) == Decimal("3000.30")


def test_before_bom_crashes_with_keyerror_date() -> None:
    with pytest.raises(KeyError) as excinfo:
        before.monthly_totals(fixture("01_excel_csv_utf8_bom.csv"))
    assert excinfo.value.args == ("date",)


def test_before_bom_header_is_read_with_hidden_character() -> None:
    with open(fixture("01_excel_csv_utf8_bom.csv"), newline="", encoding="utf-8") as f:
        assert next(csv.reader(f))[0] == "﻿date"


def test_before_cp1252_crashes_with_unicode_decode_error() -> None:
    with pytest.raises(UnicodeDecodeError) as excinfo:
        before.monthly_totals(fixture("02_excel_de_cp1252.csv"))
    assert excinfo.value.object[excinfo.value.start] == 0xFC  # the 'ü' of Bürobedarf
    assert excinfo.value.start == 57


def test_before_semicolon_puts_whole_row_in_one_column() -> None:
    with pytest.raises(KeyError) as excinfo:
        before.monthly_totals(fixture("03_semicolon_utf8.csv"))
    assert excinfo.value.args == ("amount",)


def test_before_decimal_comma_silently_under_reports() -> None:
    proc = run(BEFORE, fixture("04_decimal_comma.csv"))
    assert proc.returncode == 0  # no crash, no warning
    assert proc.stderr == ""
    assert printed_total(proc.stdout) == Decimal("2613.00")
    assert Decimal("5790.25") - printed_total(proc.stdout) == Decimal("3177.25")


def test_before_decimal_comma_drops_five_of_ten_rows() -> None:
    lines = fixture("04_decimal_comma.csv").read_text(encoding="utf-8").splitlines()[1:]
    amounts = [row[2] for row in csv.reader(lines)]
    dropped = []
    for amount in amounts:
        try:
            float(amount)  # what the original script does
        except ValueError:
            dropped.append(amount)
    assert len(amounts) == 10
    assert dropped == ["89,90", "312,40", "2.480,00", "64,80", "230,15"]


def test_before_german_dates_go_to_wrong_months() -> None:
    totals = by_month(before.monthly_totals(fixture("05_german_dates.csv")))
    assert totals == {
        "2026-03": Decimal("1250.00"),  # 03.04.2026 read as March 4
        "2026-04": Decimal("1250.00"),  # 04.05.2026 (May rent) read as April 5
        "2026-07": Decimal("49.00"),
        "2026-11": Decimal("312.40"),
        "2026-28": Decimal("89.90"),  # 28.04.2026: a month that does not exist
    }
    assert sum(totals.values()) == Decimal("2951.30")  # grand total looks right


def test_before_reads_thousands_dot_as_decimal_and_drops_na() -> None:
    proc = run(BEFORE, fixture("06_ambiguous_and_bad_rows.csv"))
    assert proc.returncode == 0
    assert proc.stderr == ""
    assert printed_total(proc.stdout) == Decimal("1251.50")
    totals = before.monthly_totals(fixture("06_ambiguous_and_bad_rows.csv"))
    assert totals[("2026-04", "Hardware")] == 1.5  # '1.500' (meant: 1500) became 1.50
    assert ("2026-04", "Software") not in totals  # 'n/a' row vanished without a message
