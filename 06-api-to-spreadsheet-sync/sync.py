"""Pull new and changed tickets from a REST JSON API into an Excel workbook.

    python sync.py --config config.example.toml [--full]

Exit codes: 0 = success, 1 = sync failed (API, network, file), 2 = config problem.
"""

from __future__ import annotations

import argparse
import http.client
import json
import logging
import os
import re
import sys
import tempfile
import time
import tomllib
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any
from urllib.error import HTTPError
from urllib.parse import urlencode, urlsplit
from urllib.request import Request, urlopen

from openpyxl import Workbook, load_workbook
from openpyxl.styles import Font, PatternFill
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.worksheet import Worksheet

log = logging.getLogger("sync")

Json = dict[str, Any]
Headers = dict[str, str]
# A transport takes (url, headers, timeout) and returns (status, headers, body).
Transport = Callable[[str, Headers, float], tuple[int, Headers, bytes]]
Sleep = Callable[[float], None]

FIELDS = "id subject customer status priority assignee created_at updated_at".split()
HEADERS = "ID|Subject|Customer|Status|Priority|Assignee|Created (UTC)|Updated (UTC)".split("|")
WIDTHS = [9, 36, 28, 10, 10, 12, 17, 17]
COL = {key: i for i, key in enumerate(FIELDS)}
DATE_FIELDS = {"created_at", "updated_at"}
STATUSES = ["open", "pending", "solved", "closed"]
PRIORITIES = ["low", "normal", "high", "urgent"]
RETRY_STATUSES = {429, 500, 502, 503, 504}
SECRET_KEY = re.compile(r"token|secret|passw|api_?key|auth|bearer", re.IGNORECASE)
ENV_NAME = re.compile(r"[A-Z_][A-Z0-9_]*")
MAX_PAGES = 10_000


class ConfigError(Exception):
    """The config file or environment is wrong; nothing was fetched or written."""


class SyncError(Exception):
    """The sync could not finish; the workbook and state were left as they were."""


@dataclass
class Config:
    base_url: str
    token_env: str
    workbook: Path
    state_file: Path
    page_size: int = 50
    timeout: float = 20.0
    max_retries: int = 4
    backoff_base: float = 1.0
    max_wait: float = 60.0
    config_text: str = field(default="", repr=False)


@dataclass
class Stats:
    pages: int = 0
    fetched: int = 0
    new: int = 0
    updated: int = 0
    unchanged: int = 0
    retries: Counter[str] = field(default_factory=Counter)  # reason -> count
    rows: int = 0
    duplicates: int = 0
    updated_ids: list[object] = field(default_factory=list)

    def summary(self) -> str:
        retries = ", ".join(f"{n} after {why}" for why, n in sorted(self.retries.items()))
        return (
            f"{self.new} new, {self.updated} updated, {self.unchanged} unchanged, "
            f"{self.duplicates} duplicates | retries: {retries or 'none'} | pages: {self.pages}, "
            f"records fetched: {self.fetched} | rows in workbook: {self.rows}"
        )


def _reject_inline_secrets(node: Json, prefix: str = "") -> None:
    for key, value in node.items():
        if isinstance(value, dict):
            _reject_inline_secrets(value, f"{prefix}{key}.")
        elif key != "token_env" and SECRET_KEY.search(key):
            raise ConfigError(f"'{prefix}{key}' looks like a credential; use api.token_env")


def load_config(path: str | Path) -> Config:
    path = Path(path)
    try:
        text = path.read_text(encoding="utf-8")
        data = tomllib.loads(text)
    except (OSError, tomllib.TOMLDecodeError) as err:
        raise ConfigError(f"cannot read {path}: {err}") from err
    _reject_inline_secrets(data)
    api, out, base = data.get("api", {}), data.get("output", {}), path.resolve().parent
    try:
        cfg = Config(
            base_url=str(api["base_url"]).rstrip("/"),
            token_env=str(api["token_env"]),
            workbook=base / out["workbook"],
            state_file=base / out["state_file"],
            page_size=int(api.get("page_size", 50)),
            timeout=float(api.get("timeout_seconds", 20)),
            max_retries=int(api.get("max_retries", 4)),
            backoff_base=float(api.get("backoff_seconds", 1)),
            max_wait=float(api.get("max_wait_seconds", 60)),
            config_text=text,
        )
    except (KeyError, ValueError) as err:
        raise ConfigError(f"missing or bad config value: {err}") from err
    url = urlsplit(cfg.base_url)
    local = url.hostname in {"127.0.0.1", "localhost", "::1"}
    if url.scheme != "https" and not (url.scheme == "http" and local):
        raise ConfigError("api.base_url must use https:// (plain http only for localhost)")
    if not ENV_NAME.fullmatch(cfg.token_env):
        raise ConfigError("api.token_env must be the NAME of an environment variable, not a token")
    if not 1 <= cfg.page_size <= 1000 or cfg.max_retries < 0 or cfg.timeout <= 0:
        raise ConfigError("page_size must be 1-1000, max_retries >= 0, timeout_seconds > 0")
    return cfg


def get_token(cfg: Config) -> str:
    token = os.environ.get(cfg.token_env, "").strip()
    if not token:
        raise ConfigError(f"environment variable {cfg.token_env} is not set")
    if len(token) >= 8 and token in cfg.config_text:
        raise ConfigError("the API token is written inside the config file; remove it from there")
    return token


def urllib_transport(url: str, headers: Headers, timeout: float) -> tuple[int, Headers, bytes]:
    if urlsplit(url).scheme not in {"http", "https"}:
        raise ValueError(f"unsupported URL scheme: {url!r}")
    request = Request(url, headers={k: v for k, v in headers.items() if k != "Authorization"})
    if "Authorization" in headers:  # unredirected: never forwarded to a redirect target
        request.add_unredirected_header("Authorization", headers["Authorization"])
    try:
        with urlopen(request, timeout=timeout) as resp:  # nosec B310 # scheme validated as http or https
            return resp.status, dict(resp.headers), resp.read()
    except HTTPError as err:
        return err.code, dict(err.headers or {}), err.read()


def retry_delay(attempt: int, headers: Headers, cfg: Config) -> float:
    """Exponential backoff, or the server's Retry-After seconds; never more than max_wait."""
    delay: float = cfg.backoff_base * 2**attempt
    retry_after = {k.lower(): v for k, v in headers.items()}.get("retry-after", "")
    if retry_after.strip().isdigit():
        delay = float(retry_after)
    return min(delay, cfg.max_wait)


def get_json(url: str, cfg: Config, token: str, transport: Transport, sleep: Sleep, stats: Stats) -> Any:
    headers = {"Authorization": f"Bearer {token}", "Accept": "application/json"}
    where = urlsplit(url).path + "?" + urlsplit(url).query  # log neither host nor token
    for attempt in range(cfg.max_retries + 1):
        try:
            status, resp_headers, body = transport(url, headers, cfg.timeout)
            problem = f"HTTP {status}"
        except (OSError, http.client.HTTPException) as err:  # timeouts, refused, cut off
            status, resp_headers, problem = 0, {}, "network error"
            log.warning("network error on %s: %s", where, err)
        if status == 200:
            try:
                return json.loads(body)
            except ValueError as err:
                raise SyncError(f"API sent invalid JSON for {where}: {err}") from err
        if status and status not in RETRY_STATUSES:
            hint = " - check the token" if status in (401, 403) else ""
            raise SyncError(f"API answered {problem} for {where}{hint}")
        if attempt == cfg.max_retries:
            raise SyncError(f"giving up on {where} after {attempt + 1} attempts: {problem}")
        delay = retry_delay(attempt, resp_headers, cfg)
        stats.retries[problem] += 1
        n = cfg.max_retries
        log.warning("%s on %s, retry %d/%d in %.1fs", problem, where, attempt + 1, n, delay)
        sleep(delay)


def parse_ts(value: object) -> datetime:
    """ISO 8601 text to a naive UTC datetime (Excel cells have no time zone)."""
    try:
        dt = datetime.fromisoformat(str(value))
    except ValueError as err:
        raise SyncError(f"bad timestamp {value!r}") from err
    return dt.astimezone(UTC).replace(tzinfo=None) if dt.tzinfo else dt


def fetch_changes(
    cfg: Config,
    token: str,
    since: str | None,
    transport: Transport,
    sleep: Sleep,
    stats: Stats,
) -> list[Json]:
    """All records changed since `since`, following next_page. The newest copy of an ID wins."""
    records: dict[Any, Json] = {}
    page = 1
    while True:
        query: dict[str, int | str] = {"page": page, "per_page": cfg.page_size}
        if since:
            query["updated_since"] = since
        url = f"{cfg.base_url}/tickets?{urlencode(query)}"
        payload = get_json(url, cfg, token, transport, sleep, stats)
        data = payload.get("data") if isinstance(payload, dict) else None
        if not isinstance(data, list):
            raise SyncError(f"page {page}: expected an object with a 'data' list")
        for rec in data:
            if not isinstance(rec, dict) or rec.get("id") is None or not rec.get("updated_at"):
                raise SyncError(f"page {page}: record without id or updated_at")
            old = records.get(rec["id"])
            if old is None or parse_ts(rec["updated_at"]) >= parse_ts(old["updated_at"]):
                records[rec["id"]] = rec
        stats.pages += 1
        stats.fetched += len(data)
        log.info("page %d: %d record(s)", page, len(data))
        if not payload.get("next_page"):
            return list(records.values())
        if stats.pages >= MAX_PAGES:
            raise SyncError(f"stopped after {MAX_PAGES} pages; the API keeps sending next_page")
        try:
            page = int(payload["next_page"])
        except (TypeError, ValueError) as err:
            raise SyncError(f"page {page}: next_page is not a page number") from err


def atomic_write(path: Path, write: Callable[[Path], object]) -> None:
    """Write a temp file in the same folder, then swap it in: a crash never leaves half a file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=path.parent)
    os.close(fd)
    try:
        write(Path(tmp))
        if path.exists():  # a new file keeps mkstemp's 0600: only its owner can read it
            os.chmod(tmp, path.stat().st_mode)
        os.replace(tmp, path)
    except PermissionError as err:
        raise SyncError(f"cannot replace {path.name} ({err}). Is it open in Excel?") from err
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def load_state(path: Path) -> Json:
    try:
        state: Json = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
        return state
    except ValueError as err:
        raise SyncError(f"state file {path.name} is unreadable; fix it or run with --full") from err


def next_state(state: Json, records: list[Json]) -> Json:
    """Cursor = newest updated_at seen, plus the IDs at exactly that time (APIs filter with >=)."""
    if not records:
        return state
    newest = max(records, key=lambda r: parse_ts(r["updated_at"]))["updated_at"]
    ids = {r["id"] for r in records if parse_ts(r["updated_at"]) == parse_ts(newest)}
    if state.get("last_updated_at") == newest:
        ids |= set(state.get("ids_at_last_updated_at", []))
    return {"last_updated_at": newest, "ids_at_last_updated_at": sorted(ids, key=str)}


def open_workbook(path: Path) -> tuple[Workbook, Worksheet]:
    if not path.exists():
        wb = Workbook()
        ws = wb.worksheets[0]
        ws.title = "tickets"
        ws.append(HEADERS)
        return wb, ws
    wb = load_workbook(path)
    if "tickets" not in wb.sheetnames:
        wb.create_sheet("tickets", 0).append(HEADERS)
    found = [c.value for c in wb["tickets"][1]][: len(HEADERS)]
    if found != HEADERS:
        raise SyncError(f"'tickets' columns were changed: found {found}, expected {HEADERS}")
    return wb, wb["tickets"]


def cell_value(key: str, value: Any) -> Any:
    if key in DATE_FIELDS and value:
        return parse_ts(value)
    return json.dumps(value) if isinstance(value, (dict, list)) else value


def merge_rows(ws: Worksheet, records: list[Json], stats: Stats) -> None:
    """Append unknown IDs at the bottom; overwrite changed IDs in their existing row."""
    row_of = {ws.cell(r, 1).value: r for r in range(2, ws.max_row + 1)}
    for rec in sorted(records, key=lambda r: (parse_ts(r["updated_at"]), str(r["id"]))):
        values = [cell_value(key, rec.get(key)) for key in FIELDS]
        row = row_of.get(rec["id"])
        if row is None:
            ws.append(values)
            row_of[rec["id"]] = ws.max_row
            stats.new += 1
        elif [ws.cell(row, i + 1).value for i in range(len(FIELDS))] != values:
            for i, value in enumerate(values):
                ws.cell(row, i + 1, value)
            stats.updated += 1
            stats.updated_ids.append(rec["id"])
        else:
            stats.unchanged += 1


def style_sheet(ws: Worksheet, widths: list[int], date_cols: dict[int, str]) -> None:
    for cell in ws[1]:
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = PatternFill("solid", fgColor="305496")
    ws.freeze_panes = "A2"
    ws.auto_filter.ref = f"A1:{get_column_letter(ws.max_column)}{ws.max_row}"
    for i, width in enumerate(widths, start=1):
        ws.column_dimensions[get_column_letter(i)].width = width
    for row in ws.iter_rows(min_row=2):
        for col, fmt in date_cols.items():
            row[col].number_format = fmt


def write_summary(wb: Workbook, ws: Worksheet) -> None:
    """Rebuild 'daily_summary': tickets per created day, by current status and priority."""
    if "daily_summary" in wb.sheetnames:
        del wb["daily_summary"]
    days: dict[date, Counter[str]] = {}
    for row in ws.iter_rows(min_row=2, values_only=True):
        created = row[COL["created_at"]]
        if row[0] is not None and isinstance(created, datetime):
            counts = days.setdefault(created.date(), Counter())
            counts.update(["total", f"s:{row[COL['status']]}", f"p:{row[COL['priority']]}"])
    seen = {key for counts in days.values() for key in counts}
    keys: list[str] = []
    for prefix, known in (("s:", STATUSES), ("p:", PRIORITIES)):
        extra = sorted(k for k in seen if k.startswith(prefix) and k[2:] not in known)
        keys += [prefix + value for value in known] + extra
    labels = [("Status: " if k[0] == "s" else "Priority: ") + k[2:] for k in keys]
    sheet = wb.create_sheet("daily_summary")
    sheet.append(["Date", "Total", *labels])
    for day in sorted(days):
        sheet.append([day, days[day]["total"]] + [days[day][k] for k in keys])
    style_sheet(sheet, [12, 8] + [15] * len(keys), {0: "yyyy-mm-dd"})


def run_sync(
    cfg: Config,
    token: str,
    transport: Transport = urllib_transport,
    sleep: Sleep | None = None,
    full: bool = False,
) -> Stats:
    """One sync run. Tests pass a fake `transport` and `sleep`; `full` ignores the saved state."""
    sleep = time.sleep if sleep is None else sleep
    stats = Stats()
    if not full and cfg.state_file.exists() and not cfg.workbook.exists():
        log.warning("%s not found; ignoring saved state, doing a full sync", cfg.workbook.name)
        full = True
    state = {} if full else load_state(cfg.state_file)
    since = state.get("last_updated_at")
    log.info("sync start: %s", f"changes since {since}" if since else "full sync")
    records = fetch_changes(cfg, token, since, transport, sleep, stats)
    # The API repeats records at exactly `since`; skip the ones the last run already wrote.
    done = set(state.get("ids_at_last_updated_at", [])) if since else set()
    fresh = [r for r in records if not (r["id"] in done and r["updated_at"] == since)]
    stats.unchanged += len(records) - len(fresh)
    wb, ws = open_workbook(cfg.workbook)
    merge_rows(ws, fresh, stats)
    ids = [ws.cell(r, 1).value for r in range(2, ws.max_row + 1)]
    ids = [i for i in ids if i is not None]
    stats.rows, stats.duplicates = len(ids), len(ids) - len(set(ids))
    if stats.new or stats.updated or not cfg.workbook.exists():
        style_sheet(ws, WIDTHS, {COL[k]: "yyyy-mm-dd hh:mm" for k in DATE_FIELDS})
        write_summary(wb, ws)
        atomic_write(cfg.workbook, wb.save)
        if stats.updated_ids:
            log.info("updated in place: IDs %s", ", ".join(map(str, stats.updated_ids)))
        log.info("saved %s", cfg.workbook.name)
    else:
        log.info("no changes; %s left untouched", cfg.workbook.name)
    new_state = next_state(state, records)
    atomic_write(cfg.state_file, lambda p: p.write_text(json.dumps(new_state, indent=2) + "\n"))
    log.info("done: %s", stats.summary())
    return stats


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Sync tickets from a JSON API into Excel.")
    parser.add_argument("--config", required=True, help="path to the TOML config file")
    parser.add_argument("--full", action="store_true", help="ignore saved state, re-fetch all")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    try:
        cfg = load_config(args.config)
        run_sync(cfg, get_token(cfg), full=args.full)
    except ConfigError as err:
        log.error("config error: %s", err)
        return 2
    except (SyncError, OSError) as err:
        log.error("sync failed: %s", err)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
