"""Pure helpers for the QA sample: check registry, launch options, report rendering.

Nothing in this module starts a browser, so it is fully unit-tested offline.
The browser checks themselves live in qa_run.py.
"""

from __future__ import annotations

import os
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import Any, TypedDict

SEVERITIES = ("High", "Medium", "Low")


class Viewport(TypedDict):
    label: str
    width: int
    height: int


VIEWPORTS: dict[str, Viewport] = {
    "desktop": {"label": "Desktop 1366 x 900", "width": 1366, "height": 900},
    "phone": {"label": "Phone 375 x 812 (touch emulation)", "width": 375, "height": 812},
}
CHROMIUM_ENV = "QA_CHROMIUM_PATH"


@dataclass(frozen=True)
class CheckSpec:
    """What one check verifies. Static, so it can also become a checklist item."""

    id: str
    area: str
    title: str
    viewport: str
    steps: tuple[str, ...]
    expected: str
    severity: str  # severity if the check fails
    bug_title: str  # bug heading if the check fails
    impact: str  # why the failure matters to the business
    run: Callable[..., Outcome] = field(compare=False, repr=False)

    def __post_init__(self) -> None:
        if self.severity not in SEVERITIES:
            raise ValueError(f"{self.id}: unknown severity {self.severity!r}")
        if self.viewport not in VIEWPORTS:
            raise ValueError(f"{self.id}: unknown viewport {self.viewport!r}")


@dataclass(frozen=True)
class Outcome:
    """What a check observed. `mark`/`clip` are CSS selectors for the bug screenshot."""

    passed: bool
    observed: str
    actual: str = ""
    mark: str | None = None
    clip: str | None = None
    tag: str = "above"  # where the check-ID label sits: above, below, left, right, inside


CheckFunction = Callable[..., Outcome]


def make_registry() -> tuple[
    list[CheckSpec], Callable[..., Callable[[CheckFunction], CheckFunction]]
]:
    """Return an empty registry and a decorator that adds a check function to it."""
    registry: list[CheckSpec] = []

    def check(**meta: Any) -> Callable[[CheckFunction], CheckFunction]:
        def wrap(fn: CheckFunction) -> CheckFunction:
            spec = CheckSpec(steps=tuple(meta.pop("steps")), run=fn, **meta)
            if any(s.id == spec.id for s in registry):
                raise ValueError(f"duplicate check id {spec.id}")
            registry.append(spec)
            return fn

        return wrap

    return registry, check


def launch_options(channel: str | None = None, env: Mapping[str, str] | None = None) -> dict[str, Any]:
    """Playwright launch kwargs: a named channel, an explicit binary, or the bundled one."""
    if channel:
        return {"channel": channel}
    path = (os.environ if env is None else env).get(CHROMIUM_ENV, "").strip()
    return {"executable_path": path} if path else {}


def horizontal_fit(left: float, width: float, viewport_width: float) -> tuple[bool, int]:
    """Does a box fit inside the viewport, and what share of it (percent) is visible?"""
    if width <= 0:
        return False, 0
    visible = max(0.0, min(left + width, viewport_width) - max(left, 0.0))
    fits = left >= 0 and left + width <= viewport_width
    return fits, round(100 * visible / width)


def is_valid_quantity_line(shown: str, line: str, unit_price: int) -> bool:
    """True when the quantity box holds a whole number >= 1 and the line price matches it."""
    try:
        qty = float(shown)
    except ValueError:
        return False
    if qty < 1 or qty != int(qty):
        return False
    return line == f"€{unit_price * int(qty):.2f}"


def check_record(spec: CheckSpec, outcome: Outcome | None, error: str = "") -> dict[str, Any]:
    """Turn a spec plus its outcome into the JSON row a client sees."""
    if outcome is None:
        result, observed = "error", f"Check could not complete: {error}"
    else:
        result, observed = ("pass" if outcome.passed else "fail"), outcome.observed
    row: dict[str, Any] = {
        "id": spec.id,
        "area": spec.area,
        "check": spec.title,
        "viewport": VIEWPORTS[spec.viewport]["label"],
        "steps": list(spec.steps),
        "expected": spec.expected,
        "observed": observed,
        "result": result,
        "severity": spec.severity if result == "fail" else None,
    }
    if outcome is not None and not outcome.passed:
        row["bug"] = {"title": spec.bug_title, "actual": outcome.actual, "impact": spec.impact}
    return row


def derive_bugs(checks: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Failed checks become bugs, ordered by severity, then by check order."""
    failed = [c for c in checks if c["result"] == "fail"]
    failed.sort(key=lambda c: SEVERITIES.index(c["severity"]))
    bugs = []
    for n, c in enumerate(failed, 1):
        bugs.append(
            {
                "id": f"B{n}",
                "check_id": c["id"],
                "severity": c["severity"],
                "area": c["area"],
                "viewport": c["viewport"],
                "title": c["bug"]["title"],
                "steps": c["steps"],
                "expected": c["expected"],
                "actual": c["bug"]["actual"],
                "impact": c["bug"]["impact"],
                "screenshot": c.get("screenshot"),
            }
        )
    return bugs


def summarize(checks: list[dict[str, Any]]) -> dict[str, Any]:
    results = [c["result"] for c in checks]
    severities = [c["severity"] for c in checks if c["result"] == "fail"]
    return {
        "checks": len(checks),
        "passed": results.count("pass"),
        "failed": results.count("fail"),
        "errors": results.count("error"),
        "by_severity": {s: severities.count(s) for s in SEVERITIES},
    }


def _cell(text: Any) -> str:
    return str(text if text is not None else "-").replace("|", "\\|").replace("\n", " ")


def _table(header: list[str], rows: list[list[Any]]) -> list[str]:
    lines = ["| " + " | ".join(header) + " |", "|" + "---|" * len(header)]
    lines += ["| " + " | ".join(_cell(v) for v in row) + " |" for row in rows]
    return lines


def summary_sentence(summary: dict[str, Any]) -> str:
    sev = summary["by_severity"]
    text = f"{summary['checks']} checks, {summary['passed']} passed, {summary['failed']} failed"
    if summary["errors"]:
        text += f", {summary['errors']} could not complete"
    if summary["failed"]:
        parts = [f"{sev[s]} {s.lower()}" for s in SEVERITIES if sev[s]]
        text += f". Bugs by severity: {', '.join(parts)}"
    return text + "."


def render_report(results: dict[str, Any]) -> str:
    """The client-facing QA report, as Markdown, rendered only from results.json."""
    checks, bugs, summary = results["checks"], results["bugs"], results["summary"]
    out = [
        f"# {results['title']}",
        "",
        f"> {results['site']}",
        "",
        f"**Result: {summary_sentence(summary)}**",
        "",
        f"- Run: {results['run_at']} ({results['duration_seconds']} s)",
        f"- Browser: {results['browser']}",
        f"- Viewports: {'; '.join(results['viewports'])}",
        f"- Target: {results['target_label']}",
        "- Start page as tested: "
        + ", ".join(f"[{name}](screenshots/overview-{name}.png)" for name in VIEWPORTS),
        "",
        "## Fix these first",
        "",
    ]
    if bugs:
        out += _table(
            ["Bug", "Severity", "Area", "What is wrong", "Check"],
            [[b["id"], b["severity"], b["area"], b["title"], b["check_id"]] for b in bugs],
        )
    else:
        out.append(f"No open bugs. All {summary['checks']} checks passed.")
    out += ["", "## Scope and coverage", ""]
    out += [f"- {line}" for line in results["scope"]]
    out.append("")
    areas = list(dict.fromkeys(c["area"] for c in checks))
    out += _table(
        ["Area", "Checks", "Passed", "Failed"],
        [
            [
                a,
                sum(c["area"] == a for c in checks),
                sum(c["area"] == a and c["result"] == "pass" for c in checks),
                sum(c["area"] == a and c["result"] != "pass" for c in checks),
            ]
            for a in areas
        ],
    )
    if bugs:
        out += ["", "## Bugs", ""]
    for b in bugs:
        out += [
            f"### {b['id']} · {b['severity']} · {b['title']}",
            "",
            f"Area: {b['area']}. Viewport: {b['viewport']}. Found by check {b['check_id']}.",
            "",
            "Steps to reproduce:",
            "",
        ]
        out += [f"{n}. {step}" for n, step in enumerate(b["steps"], 1)]
        out += [
            "",
            f"- Expected: {b['expected']}",
            f"- Actual: {b['actual']}",
            f"- Why it matters: {b['impact']}",
            "",
        ]
        if b["screenshot"]:
            out += [f"![{b['id']}: {b['title']}]({b['screenshot']})", ""]
    if out[-1]:
        out.append("")
    out += ["## All checks", ""]
    out += _table(
        ["ID", "Area", "Viewport", "Check", "Expected", "Observed", "Result", "Severity"],
        [
            [
                c["id"],
                c["area"],
                c["viewport"].split(" (")[0],
                c["check"],
                c["expected"],
                c["observed"],
                c["result"].upper(),
                c["severity"],
            ]
            for c in checks
        ],
    )
    out += ["", "## Limitations", ""]
    out += [f"- {line}" for line in results["limitations"]]
    return "\n".join(out) + "\n"


def render_checklist(specs: list[CheckSpec], site: str) -> str:
    """The regression checklist to run before each release."""
    out = [
        f"# Regression checklist: {site}",
        "",
        "Run this before each release. Every item is also an automated check in",
        "`qa_run.py`, so the same list can be run by script (`python qa_run.py`)",
        "or ticked by hand.",
        "",
        "Severity says how serious a failure would be: High blocks the release,",
        "Medium should be fixed before the next release, Low can be scheduled.",
        "",
    ]
    for area in dict.fromkeys(s.area for s in specs):
        out += [f"## {area}", ""]
        for s in (s for s in specs if s.area == area):
            out.append(
                f"- [ ] **{s.id}** {s.title} "
                f"({VIEWPORTS[s.viewport]['label'].split(' (')[0]}; "
                f"severity if it fails: {s.severity})"
            )
            out += [f"  {n}. {step}" for n, step in enumerate(s.steps, 1)]
            out += [f"  - Expected: {s.expected}", ""]
    return "\n".join(out)
