"""Shared helpers: load both script versions and run them like a user would."""

from __future__ import annotations

import importlib.util
import os
import subprocess  # nosec B404 # runs sample scripts in tests
import sys
from decimal import Decimal
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
FIXTURES = ROOT / "fixtures"
BEFORE = ROOT / "before" / "legacy_monthly_totals.py"
AFTER = ROOT / "after" / "monthly_totals.py"


def load(path: Path, name: str) -> Any:
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module  # dataclasses need the module to be registered
    spec.loader.exec_module(module)
    return module


before = load(BEFORE, "before_monthly_totals")
after = load(AFTER, "after_monthly_totals")


def run(script: Path, *args: str | Path) -> subprocess.CompletedProcess[str]:
    env = {**os.environ, "PYTHONIOENCODING": "utf-8"}
    return subprocess.run(  # nosec B603 # fixed python script argv, no shell
        [sys.executable, str(script), *map(str, args)],
        cwd=ROOT,
        capture_output=True,
        text=True,
        encoding="utf-8",
        env=env,
        check=False,
    )


def printed_total(stdout: str) -> Decimal:
    (line,) = [line for line in stdout.splitlines() if line.startswith("TOTAL")]
    return Decimal(line.split()[-1])


def by_month(totals: dict[tuple[str, str], Any]) -> dict[str, Decimal]:
    months: dict[str, Decimal] = {}
    for (month, _category), amount in totals.items():
        months[month] = months.get(month, Decimal(0)) + Decimal(str(amount))
    return {month: amount.quantize(Decimal("0.01")) for month, amount in months.items()}


def fixture(name: str) -> Path:
    return FIXTURES / name
