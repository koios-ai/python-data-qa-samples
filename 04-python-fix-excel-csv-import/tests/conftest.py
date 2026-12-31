"""Record how many tests a full run collected, for the README test-count check.

Only test selection counts as narrowing: paths or node ids other than the test
folder, -k, -m, --lf or deselected tests. Options such as -q or -p do not.
"""

import sys
from collections.abc import Sequence
from pathlib import Path

import pytest

_SAMPLE_TESTS = Path(__file__).resolve().parent
_SAMPLE_ROOT = _SAMPLE_TESTS.parent
_REPO_ROOT = _SAMPLE_ROOT.parent

for _candidate in (
    _SAMPLE_TESTS,
    _SAMPLE_ROOT,
    *(p for p in sorted(_REPO_ROOT.iterdir()) if p.is_dir() and p.name[:2].isdigit()),
):
    _text = str(_candidate)
    if _text not in sys.path:
        sys.path.append(_text)

COLLECTED: dict[str, int] = {}
_DESELECTED: list[int] = []
_FULL_TARGETS = {_SAMPLE_TESTS, _SAMPLE_ROOT}


def pytest_deselected(items: Sequence[pytest.Item]) -> None:
    sample_deselected = sum(1 for item in items if Path(item.path).resolve().is_relative_to(_SAMPLE_TESTS))
    if sample_deselected:
        _DESELECTED.append(sample_deselected)


def pytest_collection_finish(session: pytest.Session) -> None:
    option = session.config.option
    targets = getattr(option, "file_or_dir", None) or []
    sample_items = [item for item in session.items if Path(item.path).resolve().is_relative_to(_SAMPLE_TESTS)]
    selected = any(
        Path(t).resolve() not in _FULL_TARGETS and Path(t).resolve().is_relative_to(_SAMPLE_ROOT) for t in targets
    )
    narrowed = selected or bool(option.keyword) or bool(_DESELECTED) or getattr(option, "lf", False)
    if not narrowed and sample_items:
        COLLECTED["full_run"] = len(sample_items)
