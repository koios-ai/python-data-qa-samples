"""Record how many tests a full run collected, for the README test-count check.

Only test selection counts as narrowing: paths or node ids other than the test
folder, -k, -m, --lf or deselected tests. Options such as -q or -p do not.
"""

from pathlib import Path

COLLECTED: dict[str, int] = {}
_DESELECTED: list[int] = []
_FULL_TARGETS = {Path(__file__).resolve().parent, Path(__file__).resolve().parent.parent}


def pytest_deselected(items):
    _DESELECTED.append(len(items))


def pytest_collection_finish(session):
    option = session.config.option
    targets = getattr(option, "file_or_dir", None) or []
    selected = any(Path(t).resolve() not in _FULL_TARGETS for t in targets)
    narrowed = selected or option.keyword or option.markexpr or getattr(option, "lf", False)
    if not narrowed and not _DESELECTED:
        COLLECTED["full_run"] = len(session.items)
