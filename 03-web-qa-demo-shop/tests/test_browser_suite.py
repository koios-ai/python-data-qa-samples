"""Full browser run against both shop copies.

Needs a Chromium that Playwright can start: the bundled one
(`python -m playwright install chromium`), a binary named in QA_CHROMIUM_PATH,
or Microsoft Edge via QA_CHANNEL=msedge. Skipped with the reason otherwise.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from types import ModuleType

import pytest

from qa_core import launch_options
from tests import expected

CHANNEL = os.environ.get("QA_CHANNEL") or None
pytestmark = pytest.mark.external


@pytest.fixture(scope="module")
def qa_run_module() -> ModuleType:
    sync_api = pytest.importorskip("playwright.sync_api", reason="playwright is not installed")
    try:
        with sync_api.sync_playwright() as pw:
            pw.chromium.launch(**launch_options(CHANNEL)).close()
    except Exception as exc:  # no browser binary, missing system libraries, ...
        first_line = str(exc).strip().splitlines()[0] if str(exc).strip() else type(exc).__name__
        pytest.skip(
            "No browser for Playwright (set QA_CHROMIUM_PATH or QA_CHANNEL=msedge, or run "
            f"'python -m playwright install chromium'): {first_line}"
        )
    import qa_run

    return qa_run


def test_seeded_shop_yields_the_reported_bugs(
    qa_run_module: ModuleType, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    out = tmp_path / "seeded"
    argv = ["--out", str(out)] + (["--channel", CHANNEL] if CHANNEL else [])
    assert qa_run_module.main(argv) == 0
    printed = capsys.readouterr().out
    assert "10 checks, 5 passed, 5 failed. Bugs by severity: 2 high, 2 medium, 1 low." in printed

    results = json.loads((out / "results.json").read_text(encoding="utf-8"))
    summary = results["summary"]
    assert {k: summary[k] for k in expected.SEEDED} == expected.SEEDED
    assert summary["by_severity"] == expected.SEEDED_BY_SEVERITY
    assert [b["check_id"] for b in results["bugs"]] == expected.BUG_CHECKS
    assert {b["check_id"]: b["severity"] for b in results["bugs"]} == expected.BUG_SEVERITY
    c9 = next(c for c in results["checks"] if c["id"] == "C9")
    assert expected.CHECKOUT_VISIBLE in c9["observed"]
    for bug in results["bugs"]:
        png = (out / bug["screenshot"]).read_bytes()
        assert png.startswith(b"\x89PNG") and len(png) > 5_000
    assert (out / "QA_REPORT.md").is_file() and (out / "REGRESSION_CHECKLIST.md").is_file()


def test_fixed_shop_passes_every_check_on_retest(qa_run_module: ModuleType, tmp_path: Path) -> None:
    results = qa_run_module.run_suite("fixed", tmp_path / "fixed", CHANNEL)
    summary = results["summary"]
    assert {k: summary[k] for k in expected.FIXED} == expected.FIXED
    assert results["bugs"] == []
    assert not list((tmp_path / "fixed" / "screenshots").glob("C*.png"))
