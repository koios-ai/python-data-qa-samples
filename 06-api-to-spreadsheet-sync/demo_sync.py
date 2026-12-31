"""Demo: three daily syncs against the local fake API, written to an output folder.

    python demo_sync.py sample_output

Run 1 starts from an empty workbook (the API answers one request with HTTP 429).
Between run 1 and run 2 the fixture adds 8 tickets and changes 3. Run 3 has no changes.
"""

from __future__ import annotations

import dataclasses
import logging
import sys
import time
from collections.abc import Callable
from pathlib import Path

from fake_tickets_api import DEFAULT_TOKEN, FakeApi, load_fixture, serve
from sync import Stats, load_config, run_sync

HERE = Path(__file__).resolve().parent


class LineHandler(logging.Handler):
    """Collect each log record as one line of text."""

    def __init__(self, lines: list[str]) -> None:
        super().__init__()
        self.lines = lines

    def emit(self, record: logging.LogRecord) -> None:
        self.lines.append(f"{record.levelname} {record.getMessage()}")


def run_demo(out_dir: Path, sleep: Callable[[float], None] = time.sleep) -> tuple[list[Stats], list[str]]:
    out_dir.mkdir(parents=True, exist_ok=True)
    for name in ("tickets.xlsx", "sync_state.json"):
        (out_dir / name).unlink(missing_ok=True)
    lines: list[str] = []
    handler = LineHandler(lines)
    logger = logging.getLogger("sync")
    logger.addHandler(handler)
    logger.setLevel(logging.INFO)
    api = FakeApi(load_fixture("tickets_day1.json"))
    server = serve(api)
    try:
        cfg = dataclasses.replace(
            load_config(HERE / "config.example.toml"),
            base_url=f"http://127.0.0.1:{server.server_port}/api/v1",
            workbook=out_dir / "tickets.xlsx",
            state_file=out_dir / "sync_state.json",
        )
        token = DEFAULT_TOKEN  # the fake API's demo token; sync.py reads a real one from the env
        api.faults.append((2, 429, {"Retry-After": "1"}))
        runs: list[Stats] = []
        for label in ("first sync, empty workbook", "8 new and 3 changed tickets", "no changes"):
            if len(runs) == 1:
                api.upsert(load_fixture("changes_day2.json"))
            lines.append(f"--- run {len(runs) + 1}: {label}")
            runs.append(run_sync(cfg, token, sleep=sleep))
    finally:
        server.shutdown()
        server.server_close()
        logger.removeHandler(handler)
    return runs, lines


def summary_lines(runs: list[Stats]) -> list[str]:
    return [f"run {n}: {stats.summary()}" for n, stats in enumerate(runs, start=1)]


def main() -> int:
    out_dir = Path(sys.argv[1] if len(sys.argv) > 1 else "sample_output")
    runs, lines = run_demo(out_dir)
    text = "\n".join(["Summary", *summary_lines(runs), "", "Log", *lines]) + "\n"
    (out_dir / "run_log.txt").write_text(text, encoding="utf-8")
    print(text, end="")
    print(f"Wrote tickets.xlsx, sync_state.json and run_log.txt to {out_dir}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
