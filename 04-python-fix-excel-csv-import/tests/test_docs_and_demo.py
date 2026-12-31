"""README, FIX_NOTES and sample_output stay true: every quoted number comes from a real run."""

from __future__ import annotations

import re
from decimal import Decimal
from pathlib import Path

import pytest
from conftest import COLLECTED
from helpers import AFTER, BEFORE, ROOT, after, before, by_month, fixture, printed_total, run

import demo_csv_import as demo

README = (ROOT / "README.md").read_text(encoding="utf-8")
README_DE = (ROOT / "README.de.md").read_text(encoding="utf-8")
FOOTER = (
    "---\n"
    "Self-directed sample on synthetic data, not client work.\n\n"
    "AI disclosure: I work with AI coding tools, which do most of the implementation and "
    "drafting. Every result is tested before delivery, and I remain accountable for it.\n"
)


def eur(amount: Decimal) -> str:
    return f"{amount:,.2f}"


def test_demo_output_is_committed_and_current(tmp_path: Path) -> None:
    fresh = tmp_path / "sample_output"
    demo.build(fresh)
    committed = ROOT / "sample_output"
    names = sorted(p.relative_to(fresh).as_posix() for p in fresh.rglob("*") if p.is_file())
    assert names == sorted(p.relative_to(committed).as_posix() for p in committed.rglob("*") if p.is_file())
    for name in names:
        assert (fresh / name).read_bytes() == (committed / name).read_bytes(), name


def test_readme_headline_number() -> None:
    before_total = printed_total(run(BEFORE, fixture("04_decimal_comma.csv")).stdout)
    after_total = printed_total(run(AFTER, fixture("04_decimal_comma.csv")).stdout)
    headline = README.splitlines()[0]
    assert headline.startswith("# ")
    assert f"EUR {eur(after_total - before_total)}" in headline
    assert f"**EUR {eur(after_total - before_total)}**" in README
    assert "um 3.177,25 EUR zu niedrig" in README_DE  # German format of the same number
    assert (eur(before_total), eur(after_total)) == ("2,613.00", "5,790.25")
    assert f"**{eur(before_total)}, exit code 0, no warning**" in README
    assert "5 of 10 rows were dropped" in README  # counted in test_before_bugs


@pytest.mark.parametrize(
    "name",
    [
        "00_us_baseline.csv",
        "01_excel_csv_utf8_bom.csv",
        "02_excel_de_cp1252.csv",
        "03_semicolon_utf8.csv",
        "04_decimal_comma.csv",
    ],
)
def test_readme_results_row_totals(name: str) -> None:
    total = printed_total(run(AFTER, fixture(name)).stdout)
    (row,) = [line for line in README.splitlines() if line.startswith(f"| `{name}`")]
    assert eur(total) in row.split("|")[-2]  # the "Fixed script" column


def test_readme_crash_messages() -> None:
    for name, message in [
        ("01_excel_csv_utf8_bom.csv", "KeyError: 'date'"),
        ("02_excel_de_cp1252.csv", "UnicodeDecodeError"),
        ("03_semicolon_utf8.csv", "KeyError: 'amount'"),
    ]:
        proc = run(BEFORE, fixture(name))
        assert proc.returncode == 1
        assert message in proc.stderr.strip().splitlines()[-1]
        assert message in README
    assert "byte 0xfc" in run(BEFORE, fixture("02_excel_de_cp1252.csv")).stderr


def test_readme_date_numbers() -> None:
    old = by_month(before.monthly_totals(fixture("05_german_dates.csv")))
    new = by_month(after.monthly_totals(fixture("05_german_dates.csv")).totals)
    assert f"April shows {eur(old['2026-04'])} instead of {eur(new['2026-04'])}" in README
    assert "2026-28" in old
    assert "a month `2026-28` appears" in README
    assert f"April {eur(new['2026-04'])}" in README


def test_readme_ambiguous_file_numbers() -> None:
    old = run(BEFORE, fixture("06_ambiguous_and_bad_rows.csv"))
    auto = run(AFTER, fixture("06_ambiguous_and_bad_rows.csv"))
    comma = run(AFTER, fixture("06_ambiguous_and_bad_rows.csv"), "--decimal", "comma")
    assert f"{eur(printed_total(old.stdout))}, exit code {old.returncode}, no warning" in README
    assert demo.rejected_lines(auto.stderr) == [3, 4]
    assert f"exit code {auto.returncode}, lines 3 and 4 named, no output file" in README
    assert demo.rejected_lines(comma.stderr) == [4]
    assert f"it counts {eur(printed_total(comma.stdout))} and still names line 4" in README


def test_readme_scoreboard_counts() -> None:
    outcomes = {"correct": 0, "crash": 0, "silent_wrong": 0}
    fixed_ok = 0
    from make_fixtures import FIXTURES

    for spec in FIXTURES:
        old = run(BEFORE, fixture(spec.name))
        new = run(AFTER, fixture(spec.name))
        if old.returncode != 0:
            outcomes["crash"] += 1
        elif "correct" in demo.describe_before(spec, old):
            outcomes["correct"] += 1
        else:
            outcomes["silent_wrong"] += 1
            assert old.stderr == ""
        if new.returncode == 0 and spec.expected_total:
            assert printed_total(new.stdout) == Decimal(spec.expected_total)
            fixed_ok += 1
    n = len(FIXTURES)
    assert outcomes == {"correct": 1, "crash": 3, "silent_wrong": 3}
    assert f"The old script handled {outcomes['correct']} of {n} files" in README
    assert f"It crashed on {outcomes['crash']} and gave a wrong result on 3" in README
    assert f"correct total on {fixed_ok} of {n} files with exit code 0" in README
    assert f"`fixtures/`: {n} synthetic CSV files" in README


def test_readme_fixed_script_size_and_stdlib_only() -> None:
    source = AFTER.read_text(encoding="utf-8")
    lines = len(source.splitlines())
    assert lines <= 210  # brief: about 200 lines of production code
    assert f"standard library only, {lines} lines" in README
    imports = set(re.findall(r"^(?:from|import) (\w+)", source, flags=re.M))
    assert imports <= {
        "argparse", "csv", "io", "re", "sys", "collections", "dataclasses",
        "datetime", "decimal", "pathlib",
    }  # fmt: skip


def test_readme_test_count_matches_this_run() -> None:
    if "full_run" not in COLLECTED:
        pytest.skip("only checked on a full `python -m pytest -q` run")
    count = COLLECTED["full_run"]
    assert f"# {count} passed" in README
    assert f"\n{count} tests." in README


def test_readme_sections_in_order_and_footer_verbatim() -> None:
    headings = [line for line in README.splitlines() if line.startswith("## ")]
    assert headings == [
        "## The brief",
        "## What was delivered",
        "## Results",
        "## Run it yourself",
        "## How it was verified",
        "## Limits",
        "## German summary",
    ]
    assert README.endswith(FOOTER)


def test_fix_notes_name_only_existing_tests() -> None:
    notes = (ROOT / "FIX_NOTES.md").read_text(encoding="utf-8")
    named = set(re.findall(r"`(test_\w+)`", notes))
    defined = set()
    for path in (ROOT / "tests").glob("test_*.py"):
        defined |= set(re.findall(r"^def (test_\w+)", path.read_text(encoding="utf-8"), re.M))
    assert len(named) >= 12
    assert named <= defined, named - defined


def test_fix_notes_numbers() -> None:
    notes = (ROOT / "FIX_NOTES.md").read_text(encoding="utf-8")
    for text in ["`TOTAL 2613.00`", "`5790.25`", "**3177.25 EUR**", "5 of the 10 rows",
                 "`2951.30`", "`1250.00` instead of `1701.30`", "`TOTAL 1251.50`",
                 "position 57", "`1500.00`"]:  # fmt: skip
        assert text in notes, text
