"""Run the original and the fixed script on every fixture and compare the results.

Usage: python demo_csv_import.py sample_output

Writes <output_dir>/comparison.md, the full console output of every run
(<output_dir>/before/*.txt, <output_dir>/after/*.txt) and the totals CSV files
the fixed script wrote. Fixtures are read only; nothing is written next to them.
"""

from __future__ import annotations

import argparse
import os
import re
import subprocess  # nosec B404 # runs sample comparison scripts
import sys
from decimal import Decimal
from pathlib import Path

from make_fixtures import FIXTURES, Fixture

HERE = Path(__file__).resolve().parent
BEFORE = "before/legacy_monthly_totals.py"
AFTER = "after/monthly_totals.py"
REPORT_LINE = re.compile(r"^(\d{4}-\d{2})\s+.*?\s+(-?\d+\.\d{2})$")


def run(script: str, args: list[str]) -> subprocess.CompletedProcess[str]:
    """Run one script with UTF-8 console output, from the sample folder."""
    env = {**os.environ, "PYTHONIOENCODING": "utf-8"}
    return subprocess.run(  # nosec B603 # fixed python script argv, no shell
        [sys.executable, script, *args],
        cwd=HERE,
        capture_output=True,
        text=True,
        encoding="utf-8",
        env=env,
        check=False,
    )


def grand_total(stdout: str) -> Decimal | None:
    for line in stdout.splitlines():
        if line.startswith("TOTAL"):
            return Decimal(line.split()[-1])
    return None


def month_totals(stdout: str) -> dict[str, Decimal]:
    months: dict[str, Decimal] = {}
    for line in stdout.splitlines():
        match = REPORT_LINE.match(line)
        if match:
            months[match[1]] = months.get(match[1], Decimal(0)) + Decimal(match[2])
    return months


def crash_line(stderr: str) -> str | None:
    """Last line of a traceback, e.g. "KeyError: 'date'"; None if the script did not crash."""
    return stderr.strip().splitlines()[-1] if "Traceback" in stderr else None


def rejected_lines(stderr: str) -> list[int]:
    return [int(n) for n in re.findall(r"^line (\d+): rejected", stderr, flags=re.M)]


def transcript(command: str, proc: subprocess.CompletedProcess[str]) -> str:
    """Console output as a reader would see it; tracebacks cut to their last line."""
    crash = crash_line(proc.stderr)
    stderr = f"Traceback (shortened to its last line):\n{crash}\n" if crash else proc.stderr
    return f"$ {command}\n{proc.stdout}{stderr}exit code: {proc.returncode}\n"


def describe_before(fixture: Fixture, proc: subprocess.CompletedProcess[str]) -> str:
    crash = crash_line(proc.stderr)
    if crash:
        return f"crash: `{crash}`"
    total = grand_total(proc.stdout)
    text = f"TOTAL {total} (exit {proc.returncode}, no warning)"
    if fixture.expected_total is None or total is None:
        return text
    gap = Decimal(fixture.expected_total) - total
    if gap > 0:
        return f"{text}: **under-reported by {gap}**"
    if gap < 0:
        return f"{text}: **over-reported by {-gap}**"
    expected = {m: Decimal(t) for m, t in fixture.expected_months}
    if month_totals(proc.stdout) != expected:
        months = ", ".join(sorted(month_totals(proc.stdout)))
        return f"{text}: total right, **months wrong** ({months})"
    return f"{text}: correct"


def describe_after(args: tuple[str, ...], proc: subprocess.CompletedProcess[str]) -> str:
    label = f"`{' '.join(args)}`: " if args else ""
    text = f"{label}TOTAL {grand_total(proc.stdout)} (exit {proc.returncode})"
    lines = rejected_lines(proc.stderr)
    if lines:
        text += f", rejected line(s) {', '.join(map(str, lines))}, no output file"
    return text


def build(out_dir: Path, label: str | None = None) -> Path:
    """label: the output folder as the user typed it, shown in the recorded commands."""
    label = label or out_dir.name
    (out_dir / "before").mkdir(parents=True, exist_ok=True)
    (out_dir / "after").mkdir(parents=True, exist_ok=True)
    rows = []
    for fixture in FIXTURES:
        source = f"fixtures/{fixture.name}"
        stem = Path(fixture.name).stem
        before = run(BEFORE, [source])
        (out_dir / "before" / f"{stem}.txt").write_text(
            transcript(f"python {BEFORE} {source}", before), encoding="utf-8", newline="\n"
        )
        after_cells, after_log = [], []
        for args in fixture.after_args:
            suffix = "".join(f"_{a.lstrip('-')}" for a in args)
            out_csv = out_dir / "after" / f"{stem}{suffix}.totals.csv"
            proc = run(AFTER, [source, *args, "--out", str(out_csv)])
            shown = f"{label}/after/{out_csv.name}"
            command = " ".join(["python", AFTER, source, *args, "--out", shown])
            after_log.append(transcript(command, proc))
            after_cells.append(describe_after(args, proc))
        (out_dir / "after" / f"{stem}.txt").write_text("\n".join(after_log), encoding="utf-8", newline="\n")
        correct = fixture.expected_total or "cannot be known until line 4 is corrected"
        rows.append(
            f"| `{fixture.name}` | {fixture.saved_as} | {describe_before(fixture, before)} "
            f"| {'<br>'.join(after_cells)} | {correct} |"
        )
    report = out_dir / "comparison.md"
    report.write_text(
        "# Before / after comparison\n\n"
        f"Generated by `python demo_csv_import.py {label}`. Amounts in EUR. Full console output "
        "of every run is in `before/` and `after/`.\n\n"
        "| Fixture | How the file was saved | Original script | Fixed script | Correct total |\n"
        "|---|---|---|---|---|\n" + "\n".join(rows) + "\n\n"
        "Exit codes of the fixed script: 0 = every row used, 1 = rows rejected "
        "(totals incomplete, no output file), 2 = file could not be read.\n",
        encoding="utf-8",
        newline="\n",
    )
    return report


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("output_dir", help="new directory for the results, e.g. sample_output")
    args = parser.parse_args()
    print(f"wrote {build(Path(args.output_dir).resolve(), args.output_dir)}")


if __name__ == "__main__":
    main()
