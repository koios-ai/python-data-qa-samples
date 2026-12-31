"""Every number quoted in README.md is produced here and asserted."""

import re
from datetime import datetime
from pathlib import Path

import pytest
from openpyxl import load_workbook

from demo_sync import run_demo, summary_lines
from fake_tickets_api import load_fixture
from sync import Stats

HERE = Path(__file__).resolve().parent.parent
Demo = tuple[Path, list[Stats], list[str], list[float]]  # folder, runs, log lines, waits


@pytest.fixture(scope="module")
def demo(tmp_path_factory: pytest.TempPathFactory) -> Demo:
    out = tmp_path_factory.mktemp("demo")
    sleeps: list[float] = []
    runs, log_lines = run_demo(out, sleep=sleeps.append)
    return out, runs, log_lines, sleeps


def test_fixtures_hold_120_tickets_then_8_new_and_3_changed() -> None:
    day1, changes = load_fixture("tickets_day1.json"), load_fixture("changes_day2.json")
    known = {t["id"] for t in day1}
    assert len(day1) == 120
    assert sum(t["id"] not in known for t in changes) == 8
    assert sum(t["id"] in known for t in changes) == 3


def test_run_1_first_sync(demo: Demo) -> None:
    _, runs, log_lines, sleeps = demo
    r1 = runs[0]
    assert (r1.new, r1.updated, r1.unchanged, r1.duplicates) == (120, 0, 0, 0)
    assert (r1.pages, r1.fetched, r1.rows) == (3, 120, 120)
    assert r1.retries == {"HTTP 429": 1}
    assert sleeps == [1.0]  # waited the 1 second the server asked for in Retry-After
    assert "WARNING HTTP 429 on /api/v1/tickets?page=2&per_page=50, retry 1/4 in 1.0s" in log_lines


def test_run_2_appends_8_and_updates_3_in_place(demo: Demo) -> None:
    _, runs, log_lines, _ = demo
    r2 = runs[1]
    assert (r2.new, r2.updated, r2.unchanged, r2.duplicates) == (8, 3, 1, 0)
    assert (r2.pages, r2.fetched, r2.rows) == (1, 12, 128)
    assert r2.updated_ids == [1005, 1043, 1078]
    assert "INFO updated in place: IDs 1005, 1043, 1078" in log_lines


def test_run_3_without_changes_leaves_the_workbook_alone(demo: Demo) -> None:
    _, runs, log_lines, _ = demo
    r3 = runs[2]
    assert (r3.new, r3.updated, r3.unchanged, r3.duplicates, r3.rows) == (0, 0, 1, 0, 128)
    assert "INFO no changes; tickets.xlsx left untouched" in log_lines


def test_workbook_after_demo(demo: Demo) -> None:
    out = demo[0]
    wb = load_workbook(out / "tickets.xlsx")
    assert wb.sheetnames == ["tickets", "daily_summary"]
    ids = [r[0] for r in wb["tickets"].iter_rows(min_row=2, values_only=True)]
    assert len(ids) == len(set(ids)) == 128
    assert ids[-8:] == list(range(1121, 1129))  # new tickets appended at the bottom
    summary = list(wb["daily_summary"].iter_rows(min_row=2, values_only=True))
    assert len(summary) == 6  # 2026-11-02 .. 2026-11-07
    assert [row[:2] for row in summary] == [(datetime(2026, 11, d), 24) for d in range(2, 7)] + [
        (datetime(2026, 11, 7), 8)
    ]
    assert sum(int(str(row[1])) for row in summary) == 128


def test_committed_sample_output_matches_a_fresh_run(demo: Demo) -> None:
    _, runs, log_lines, _ = demo
    committed = (HERE / "sample_output" / "run_log.txt").read_text(encoding="utf-8")
    assert committed.splitlines()[1:4] == summary_lines(runs)
    assert committed.splitlines()[6:] == log_lines


def test_readme_numbers_match_the_demo(demo: Demo) -> None:
    _, runs, _, _ = demo
    readme = (HERE / "README.md").read_text(encoding="utf-8")
    for line in summary_lines(runs):
        assert line in readme
    headline = readme.splitlines()[0]
    assert re.search(r"120 tickets.*8 new.*3 changed.*0 duplicate", headline)
