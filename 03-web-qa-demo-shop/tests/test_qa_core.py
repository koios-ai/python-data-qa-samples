"""Fast offline tests: pure helpers, the check registry and the committed sample output."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

import qa_run
from qa_core import (
    CHROMIUM_ENV,
    Outcome,
    check_record,
    derive_bugs,
    horizontal_fit,
    is_valid_quantity_line,
    launch_options,
    make_registry,
    render_checklist,
    render_report,
    summarize,
    summary_sentence,
)
from tests import expected

HERE = Path(__file__).resolve().parents[1]
SEEDED_OUT = HERE / "sample_output"
FIXED_OUT = SEEDED_OUT / "retest-after-fixes"


def _load(folder: Path) -> dict:
    return json.loads((folder / "results.json").read_text(encoding="utf-8"))


def _spec_registry():
    registry, check = make_registry()

    def meta(cid, severity):
        return dict(
            id=cid,
            area="Basket",
            title=f"title {cid}",
            viewport="desktop",
            steps=["Open the shop.", "Do the thing."],
            expected="It works.",
            severity=severity,
            bug_title=f"bug {cid}",
            impact="Costs orders.",
        )

    @check(**meta("C1", "Low"))
    def low(page):
        return Outcome(False, "broken", "It is broken.")

    @check(**meta("C2", "High"))
    def high(page):
        return Outcome(False, "broken", "It is broken.")

    @check(**meta("C3", "Medium"))
    def ok(page):
        return Outcome(True, "fine")

    return registry, check, meta


# ------------------------------------------------------------ pure helpers


def test_launch_options_prefers_channel_then_env_then_bundled():
    assert launch_options("msedge", {CHROMIUM_ENV: "/x/chrome"}) == {"channel": "msedge"}
    assert launch_options(None, {CHROMIUM_ENV: " /x/chrome "}) == {"executable_path": "/x/chrome"}
    assert launch_options(None, {CHROMIUM_ENV: ""}) == {}
    assert launch_options(None, {}) == {}


@pytest.mark.parametrize(
    ("left", "width", "edge", "result"),
    [
        (16, 343, 375, (True, 100)),
        (37, 430, 359, (False, 75)),
        (-50, 100, 375, (False, 50)),
        (400, 50, 375, (False, 0)),
        (0, 0, 375, (False, 0)),
    ],
)
def test_horizontal_fit(left, width, edge, result):
    assert horizontal_fit(left, width, edge) == result


@pytest.mark.parametrize(
    ("shown", "line", "ok"),
    [
        ("1", "€24.00", True),
        ("3", "€72.00", True),
        ("2", "€24.00", False),
        ("0", "€24.00", False),
        ("-1", "€-24.00", False),
        ("1.5", "€36.00", False),
        ("", "€24.00", False),
    ],
)
def test_is_valid_quantity_line(shown, line, ok):
    assert is_valid_quantity_line(shown, line, unit_price=24) is ok


def test_registry_rejects_duplicates_and_unknown_values():
    _, check, meta = _spec_registry()
    with pytest.raises(ValueError, match="duplicate"):
        check(**meta("C1", "Low"))(lambda page: Outcome(True, ""))
    with pytest.raises(ValueError, match="severity"):
        check(**meta("C9", "Critical"))(lambda page: Outcome(True, ""))
    with pytest.raises(ValueError, match="viewport"):
        check(**{**meta("C8", "Low"), "viewport": "tablet"})(lambda page: Outcome(True, ""))


def test_failed_checks_become_bugs_ordered_by_severity():
    registry, _, _ = _spec_registry()
    rows = [check_record(spec, spec.run(None)) for spec in registry]
    rows.append(check_record(registry[0], None, "TimeoutError: no #total"))
    assert [r["result"] for r in rows] == ["fail", "fail", "pass", "error"]
    assert rows[2]["severity"] is None and rows[3]["severity"] is None
    bugs = derive_bugs(rows)
    assert [(b["id"], b["check_id"], b["severity"]) for b in bugs] == [
        ("B1", "C2", "High"),
        ("B2", "C1", "Low"),
    ]
    summary = summarize(rows)
    assert summary == {
        "checks": 4,
        "passed": 1,
        "failed": 2,
        "errors": 1,
        "by_severity": {"High": 1, "Medium": 0, "Low": 1},
    }
    assert summary_sentence(summary) == (
        "4 checks, 1 passed, 2 failed, 1 could not complete. Bugs by severity: 1 high, 1 low."
    )


def test_report_without_bugs_says_so_and_escapes_pipes():
    results = _load(FIXED_OUT)
    results["checks"][0]["observed"] = "a | b"
    text = render_report(results)
    assert f"No open bugs. All {expected.CHECK_COUNT} checks passed." in text
    assert "## Bugs" not in text
    assert "a \\| b" in text


# ------------------------------------------------------- check registry


def test_registry_has_ten_documented_checks():
    ids = [spec.id for spec in qa_run.CHECKS]
    assert ids == [f"C{n}" for n in range(1, expected.CHECK_COUNT + 1)]
    for spec in qa_run.CHECKS:
        assert spec.steps and spec.expected and spec.impact and callable(spec.run)


# ------------------------------------------------- committed sample output


def test_committed_seeded_results_match_readme_numbers():
    results = _load(SEEDED_OUT)
    summary = results["summary"]
    assert {k: summary[k] for k in expected.SEEDED} == expected.SEEDED
    assert summary["by_severity"] == expected.SEEDED_BY_SEVERITY
    assert [b["check_id"] for b in results["bugs"]] == expected.BUG_CHECKS
    assert {b["check_id"]: b["severity"] for b in results["bugs"]} == expected.BUG_SEVERITY
    c9 = next(c for c in results["checks"] if c["id"] == "C9")
    assert expected.CHECKOUT_VISIBLE in c9["observed"]
    assert results["viewports"] == [
        "Desktop 1366 x 900",
        "Phone 375 x 812 (touch emulation)",
    ]


def test_committed_retest_results_all_pass():
    summary = _load(FIXED_OUT)["summary"]
    assert {k: summary[k] for k in expected.FIXED} == expected.FIXED


@pytest.mark.parametrize("folder", [SEEDED_OUT, FIXED_OUT], ids=["seeded", "retest"])
def test_committed_report_and_checklist_are_in_sync(folder):
    results = _load(folder)
    assert (folder / "QA_REPORT.md").read_text(encoding="utf-8") == render_report(results)
    checklist = (folder / "REGRESSION_CHECKLIST.md").read_text(encoding="utf-8")
    assert checklist == render_checklist(qa_run.CHECKS, qa_run.SITE)
    for bug in results["bugs"]:
        assert (folder / bug["screenshot"]).is_file()
    for viewport in ("desktop", "phone"):
        assert (folder / "screenshots" / f"overview-{viewport}.png").is_file()
    raw = (folder / "results.json").read_text(encoding="utf-8")
    assert "/home/" not in raw and "C:\\" not in raw and "127.0.0.1:" not in raw


def test_checklist_has_one_item_per_check():
    text = render_checklist(qa_run.CHECKS, qa_run.SITE)
    assert text.count("- [ ] **C") == expected.CHECK_COUNT


def test_readme_quotes_the_asserted_numbers():
    readme = (HERE / "README.md").read_text(encoding="utf-8")
    s, sev = expected.SEEDED, expected.SEEDED_BY_SEVERITY
    assert f"{s['checks']} checks: {s['passed']} passed, {s['failed']} failed." in readme
    assert (
        f"{s['failed']} bugs: {sev['High']} high, {sev['Medium']} medium, {sev['Low']} low."
        in readme
    )
    assert f"{s['failed']} bugs found and reported" in readme
    assert "75% of the button is visible" in readme and expected.CHECKOUT_VISIBLE.startswith("75%")
    f = expected.FIXED
    assert f"{f['checks']} checks, {f['passed']} passed, {f['failed']} failed." in readme
    for check_id, severity in expected.BUG_SEVERITY.items():
        assert f"| {severity} |" in readme and f"| {check_id} |" in readme
    assert readme.rstrip().endswith("I remain accountable for it.")


def test_run_refuses_a_non_empty_output_folder(tmp_path, capsys):
    keep = tmp_path / "notes.txt"
    keep.write_text("client notes", encoding="utf-8")
    assert qa_run.main(["--out", str(tmp_path)]) == 1
    assert "is not empty" in capsys.readouterr().out
    assert keep.read_text(encoding="utf-8") == "client notes"
    assert sorted(p.name for p in tmp_path.iterdir()) == ["notes.txt"]
