import json
import os
from datetime import datetime
from pathlib import Path
from typing import Any, Never

import pytest
from openpyxl import load_workbook

import sync
from fake_tickets_api import DEFAULT_TOKEN, FakeApi, Ticket, load_fixture, serve
from sync import Config, Headers, Stats, SyncError, run_sync

HERE = Path(__file__).resolve().parent.parent
Reply = tuple[int, Headers, bytes]


def make_cfg(tmp_path: Path, **overrides: Any) -> Config:
    values: dict[str, Any] = {
        "base_url": "http://127.0.0.1:1/api/v1",
        "token_env": "TICKETS_API_TOKEN",  # nosec B105 # environment variable name constant
        "workbook": tmp_path / "out" / "tickets.xlsx",
        "state_file": tmp_path / "out" / "sync_state.json",
    }
    return Config(**(values | overrides))


class Sleeps(list[float]):
    def __call__(self, seconds: float) -> None:
        self.append(seconds)


def sync_once(cfg: Config, api: FakeApi, sleep: Sleeps | None = None, **kwargs: Any) -> Stats:
    return run_sync(
        cfg,
        DEFAULT_TOKEN,
        transport=api.transport,
        sleep=Sleeps() if sleep is None else sleep,
        **kwargs,
    )


def ticket(tid: int, updated: str = "2026-11-02T09:00:00Z", **extra: Any) -> Ticket:
    return {
        "id": tid,
        "subject": f"Ticket {tid}",
        "customer": "someone@example.com",
        "status": "open",
        "priority": "normal",
        "assignee": None,
        "created_at": updated,
        "updated_at": updated,
    } | extra


def sheet_rows(cfg: Config) -> list[tuple[Any, ...]]:
    ws = load_workbook(cfg.workbook)["tickets"]
    return list(ws.iter_rows(min_row=2, values_only=True))


# --- pagination ---------------------------------------------------------------------------


def test_pagination_follows_next_page_until_the_last_page(tmp_path: Path) -> None:
    api = FakeApi(load_fixture("tickets_day1.json"))
    stats = sync_once(make_cfg(tmp_path), api)
    assert [r.split("?")[1] for r in api.requests] == [
        "page=1&per_page=50",
        "page=2&per_page=50",
        "page=3&per_page=50",
    ]
    assert (stats.pages, stats.fetched, stats.new, stats.rows) == (3, 120, 120, 120)


def test_small_page_size_gives_same_rows(tmp_path: Path) -> None:
    api = FakeApi(load_fixture("tickets_day1.json"))
    stats = sync_once(make_cfg(tmp_path, page_size=7), api)
    assert stats.pages == 18  # ceil(120 / 7)
    assert sorted(r[0] for r in sheet_rows(make_cfg(tmp_path))) == list(range(1001, 1121))


def test_same_id_on_two_pages_is_written_once_with_newest_data(tmp_path: Path) -> None:
    pages = {
        1: {"data": [ticket(1, "2026-11-02T09:00:00Z")], "next_page": 2},
        2: {"data": [ticket(1, "2026-11-02T10:00:00Z", status="solved")], "next_page": None},
    }

    def transport(url: str, headers: Headers, timeout: float) -> Reply:
        page = int(url.split("page=")[1].split("&")[0])
        return 200, {}, json.dumps(pages[page]).encode()

    cfg = make_cfg(tmp_path)
    stats = run_sync(cfg, "t", transport=transport, sleep=Sleeps())
    assert (stats.fetched, stats.new, stats.rows) == (2, 1, 1)
    assert sheet_rows(cfg)[0][3] == "solved"


def test_endless_next_page_is_stopped(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sync, "MAX_PAGES", 5)

    def transport(url: str, headers: Headers, timeout: float) -> Reply:
        return 200, {}, json.dumps({"data": [], "next_page": 1}).encode()

    with pytest.raises(SyncError, match="5 pages"):
        run_sync(make_cfg(tmp_path), "t", transport=transport, sleep=Sleeps())


def test_malformed_payload_fails_cleanly(tmp_path: Path) -> None:
    for body in (b"not json", b'{"items": []}', b'{"data": [{"subject": "no id"}]}'):
        with pytest.raises(SyncError):
            run_sync(make_cfg(tmp_path), "t", transport=lambda *a, b=body: (200, {}, b), sleep=Sleeps())
    assert not make_cfg(tmp_path).workbook.exists()


# --- retry and backoff --------------------------------------------------------------------


def test_429_honours_retry_after(tmp_path: Path) -> None:
    api = FakeApi(load_fixture("tickets_day1.json"))
    api.faults.append((2, 429, {"Retry-After": "7"}))
    sleeps = Sleeps()
    stats = sync_once(make_cfg(tmp_path), api, sleeps)
    assert sleeps == [7.0]
    assert stats.retries == {"HTTP 429": 1}
    assert stats.rows == 120


def test_retry_after_is_capped_at_max_wait(tmp_path: Path) -> None:
    api = FakeApi([ticket(1)])
    api.faults.append((1, 429, {"Retry-After": "3600"}))
    sleeps = Sleeps()
    sync_once(make_cfg(tmp_path, max_wait=30), api, sleeps)
    assert sleeps == [30.0]


def test_5xx_without_retry_after_uses_exponential_backoff(tmp_path: Path) -> None:
    api = FakeApi([ticket(1)])
    api.faults += [(1, 503, {}), (1, 502, {}), (1, 500, {}), (1, 504, {})]
    sleeps = Sleeps()
    stats = sync_once(make_cfg(tmp_path, max_retries=4), api, sleeps)
    assert sleeps == [1.0, 2.0, 4.0, 8.0]
    assert stats.retries == {"HTTP 500": 1, "HTTP 502": 1, "HTTP 503": 1, "HTTP 504": 1}
    assert stats.rows == 1


def test_gives_up_after_max_retries_and_leaves_files_alone(tmp_path: Path) -> None:
    api = FakeApi([ticket(1)])
    api.faults += [(1, 503, {})] * 10
    sleeps = Sleeps()
    with pytest.raises(SyncError, match="after 5 attempts"):
        sync_once(make_cfg(tmp_path, max_retries=4), api, sleeps)
    assert sleeps == [1.0, 2.0, 4.0, 8.0]
    assert not make_cfg(tmp_path).workbook.exists()
    assert not make_cfg(tmp_path).state_file.exists()


def test_network_errors_are_retried(tmp_path: Path) -> None:
    api = FakeApi([ticket(1)])
    calls = []

    def flaky(url: str, headers: Headers, timeout: float) -> Reply:
        calls.append(timeout)
        if len(calls) == 1:
            raise TimeoutError("timed out")
        return api.transport(url, headers, timeout)

    stats = run_sync(make_cfg(tmp_path, timeout=5), DEFAULT_TOKEN, transport=flaky, sleep=Sleeps())
    assert calls == [5, 5]
    assert stats.retries == {"network error": 1}


def test_wrong_token_is_not_retried(tmp_path: Path) -> None:
    api = FakeApi([ticket(1)])
    sleeps = Sleeps()
    with pytest.raises(SyncError, match="401.*check the token"):
        run_sync(make_cfg(tmp_path), "wrong-token", transport=api.transport, sleep=sleeps)
    assert sleeps == []
    assert len(api.requests) == 1


# --- incremental sync, idempotence, updates in place -------------------------------------


def test_second_run_without_changes_adds_nothing(tmp_path: Path) -> None:
    cfg = make_cfg(tmp_path)
    api = FakeApi(load_fixture("tickets_day1.json"))
    sync_once(cfg, api)
    before = cfg.workbook.read_bytes()
    stats = sync_once(cfg, api)
    assert (stats.new, stats.updated, stats.unchanged, stats.duplicates) == (0, 0, 1, 0)
    assert stats.rows == 120
    assert "updated_since=2026-11-07T01%3A31%3A00Z" in api.requests[-1]
    assert cfg.workbook.read_bytes() == before  # untouched, so it can stay open in Excel


def test_lost_state_file_still_creates_no_duplicates(tmp_path: Path) -> None:
    cfg = make_cfg(tmp_path)
    api = FakeApi(load_fixture("tickets_day1.json"))
    sync_once(cfg, api)
    cfg.state_file.unlink()
    stats = sync_once(cfg, api)
    assert (stats.fetched, stats.new, stats.unchanged, stats.duplicates, stats.rows) == (
        120,
        0,
        120,
        0,
        120,
    )


def test_full_flag_ignores_state(tmp_path: Path) -> None:
    cfg = make_cfg(tmp_path)
    api = FakeApi(load_fixture("tickets_day1.json"))
    sync_once(cfg, api)
    stats = sync_once(cfg, api, full=True)
    assert (stats.fetched, stats.new, stats.rows) == (120, 0, 120)
    assert "updated_since" not in api.requests[-1]


def test_changed_ticket_is_updated_in_its_existing_row(tmp_path: Path) -> None:
    cfg = make_cfg(tmp_path)
    api = FakeApi(load_fixture("tickets_day1.json"))
    sync_once(cfg, api)
    position = [r[0] for r in sheet_rows(cfg)].index(1005)
    changed = load_fixture("tickets_day1.json")[4]
    api.upsert([changed | {"status": "closed", "updated_at": "2026-11-08T09:00:00Z"}])
    stats = sync_once(cfg, api)
    rows = sheet_rows(cfg)
    assert (stats.new, stats.updated, stats.rows) == (0, 1, 120)
    assert stats.updated_ids == [1005]
    assert rows[position][0] == 1005
    assert rows[position][3] == "closed"
    assert rows[position][7] == datetime(2026, 11, 8, 9, 0)


def test_team_notes_in_extra_columns_survive_an_update(tmp_path: Path) -> None:
    cfg = make_cfg(tmp_path)
    api = FakeApi([ticket(1), ticket(2)])
    sync_once(cfg, api)
    wb = load_workbook(cfg.workbook)
    wb["tickets"]["I1"] = "Team note"
    wb["tickets"]["I3"] = "called customer"
    wb.save(cfg.workbook)
    api.upsert([ticket(2, "2026-11-03T08:00:00Z", status="solved")])
    stats = sync_once(cfg, api)
    ws = load_workbook(cfg.workbook)["tickets"]
    assert stats.updated_ids == [2]
    assert (ws["A3"].value, ws["D3"].value, ws["I3"].value) == (2, "solved", "called customer")


def test_other_sheets_in_the_workbook_are_kept(tmp_path: Path) -> None:
    cfg = make_cfg(tmp_path)
    api = FakeApi(load_fixture("tickets_day1.json"))
    sync_once(cfg, api)
    wb = load_workbook(cfg.workbook)
    wb.create_sheet("team notes")["A1"] = "keep me"
    wb.save(cfg.workbook)
    api.upsert(load_fixture("changes_day2.json"))
    sync_once(cfg, api)
    wb = load_workbook(cfg.workbook)
    assert wb["team notes"]["A1"].value == "keep me"
    assert {"tickets", "daily_summary", "team notes"} <= set(wb.sheetnames)


def test_changed_columns_stop_the_sync(tmp_path: Path) -> None:
    cfg = make_cfg(tmp_path)
    api = FakeApi([ticket(1)])
    sync_once(cfg, api)
    wb = load_workbook(cfg.workbook)
    wb["tickets"].insert_cols(2)
    wb.save(cfg.workbook)
    with pytest.raises(SyncError, match="columns were changed"):
        sync_once(cfg, api, full=True)


# --- state file ---------------------------------------------------------------------------


def test_state_file_holds_cursor_and_ids_at_cursor(tmp_path: Path) -> None:
    cfg = make_cfg(tmp_path)
    sync_once(cfg, FakeApi(load_fixture("tickets_day1.json")))
    state = json.loads(cfg.state_file.read_text())
    assert state == {"last_updated_at": "2026-11-07T01:31:00Z", "ids_at_last_updated_at": [1118]}


def test_tickets_sharing_the_cursor_time_are_all_remembered(tmp_path: Path) -> None:
    cfg = make_cfg(tmp_path)
    api = FakeApi([ticket(1, "2026-11-02T09:00:00Z"), ticket(2, "2026-11-02T09:00:00Z")])
    sync_once(cfg, api)
    api.upsert([ticket(3, "2026-11-02T09:00:00Z")])  # arrives late with the same timestamp
    stats = sync_once(cfg, api)
    assert (stats.new, stats.unchanged) == (1, 2)
    state = json.loads(cfg.state_file.read_text())
    assert state["ids_at_last_updated_at"] == [1, 2, 3]


def test_corrupt_state_file_is_reported(tmp_path: Path) -> None:
    cfg = make_cfg(tmp_path)
    sync_once(cfg, FakeApi([ticket(1)]))
    cfg.state_file.write_text("{not json")
    with pytest.raises(SyncError, match="--full"):
        sync_once(cfg, FakeApi([ticket(1)]))


# --- atomic write -------------------------------------------------------------------------


def test_crash_while_saving_keeps_the_old_workbook(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    cfg = make_cfg(tmp_path)
    api = FakeApi(load_fixture("tickets_day1.json"))
    sync_once(cfg, api)
    before = cfg.workbook.read_bytes()
    state_before = cfg.state_file.read_text()

    def crash(self: object, filename: str | Path) -> Never:
        Path(filename).write_bytes(b"half a zip file")
        raise OSError("disk full")

    monkeypatch.setattr("openpyxl.Workbook.save", crash)
    api.upsert(load_fixture("changes_day2.json"))
    with pytest.raises(OSError, match="disk full"):
        sync_once(cfg, api)
    assert cfg.workbook.read_bytes() == before
    assert cfg.state_file.read_text() == state_before  # cursor not moved: next run retries
    assert sorted(os.listdir(cfg.workbook.parent)) == ["sync_state.json", "tickets.xlsx"]


@pytest.mark.skipif(os.name == "nt", reason="POSIX file modes")
def test_new_files_are_private_and_replaced_files_keep_their_permissions(tmp_path: Path) -> None:
    cfg = make_cfg(tmp_path)
    api = FakeApi(load_fixture("tickets_day1.json"))
    sync_once(cfg, api)
    assert cfg.workbook.stat().st_mode & 0o777 == 0o600
    assert cfg.state_file.stat().st_mode & 0o777 == 0o600
    cfg.workbook.chmod(0o664)
    api.upsert(load_fixture("changes_day2.json"))
    sync_once(cfg, api)
    assert cfg.workbook.stat().st_mode & 0o777 == 0o664


def test_workbook_open_in_excel_gives_a_clear_error(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def locked(src: str, dst: Path) -> Never:
        raise PermissionError(13, "Permission denied")

    monkeypatch.setattr(os, "replace", locked)
    with pytest.raises(SyncError, match="open in Excel"):
        sync_once(make_cfg(tmp_path), FakeApi([ticket(1)]))
    assert os.listdir(make_cfg(tmp_path).workbook.parent) == []


# --- workbook format ----------------------------------------------------------------------


def test_tickets_sheet_is_formatted_with_real_dates(tmp_path: Path) -> None:
    cfg = make_cfg(tmp_path)
    sync_once(cfg, FakeApi(load_fixture("tickets_day1.json")))
    ws = load_workbook(cfg.workbook)["tickets"]
    assert ws.freeze_panes == "A2"
    assert ws.auto_filter.ref == "A1:H121"
    assert [c.value for c in ws[1]] == sync.HEADERS
    assert ws["A1"].font.bold
    assert isinstance(ws["G2"].value, datetime)
    assert ws["G2"].number_format == "yyyy-mm-dd hh:mm"


def test_timestamps_with_offsets_are_stored_as_utc(tmp_path: Path) -> None:
    cfg = make_cfg(tmp_path)
    sync_once(cfg, FakeApi([ticket(1, "2026-11-02T10:30:00+01:00")]))
    assert sheet_rows(cfg)[0][7] == datetime(2026, 11, 2, 9, 30)


def test_daily_summary_counts_by_status_and_priority(tmp_path: Path) -> None:
    cfg = make_cfg(tmp_path)
    api = FakeApi([
        ticket(1, "2026-11-02T09:00:00Z", priority="high"),
        ticket(2, "2026-11-02T10:00:00Z", status="solved"),
        ticket(3, "2026-11-03T09:00:00Z", status="on-hold"),
    ])
    sync_once(cfg, api)
    ws = load_workbook(cfg.workbook)["daily_summary"]
    rows = list(ws.iter_rows(values_only=True))
    statuses = ("open", "pending", "solved", "closed", "on-hold")
    priorities = ("low", "normal", "high", "urgent")
    assert rows[0] == (
        "Date",
        "Total",
        *(f"Status: {s}" for s in statuses),
        *(f"Priority: {p}" for p in priorities),
    )
    assert rows[1] == (datetime(2026, 11, 2), 2, 1, 0, 1, 0, 0, 0, 1, 1, 0)
    assert rows[2] == (datetime(2026, 11, 3), 1, 0, 0, 0, 0, 1, 0, 1, 0, 0)
    assert ws["A2"].number_format == "yyyy-mm-dd"


# --- real HTTP on 127.0.0.1 through urllib -------------------------------------------------


def test_urllib_transport_against_local_http_server(tmp_path: Path) -> None:
    api = FakeApi(load_fixture("tickets_day1.json"))
    api.faults.append((3, 503, {"Retry-After": "2"}))
    server = serve(api)
    try:
        cfg = make_cfg(tmp_path, base_url=f"http://127.0.0.1:{server.server_port}/api/v1")
        sleeps = Sleeps()
        stats = run_sync(cfg, DEFAULT_TOKEN, sleep=sleeps)
        with pytest.raises(SyncError, match="401"):
            run_sync(cfg, "wrong-token", sleep=sleeps)
    finally:
        server.shutdown()
        server.server_close()
    assert (stats.pages, stats.rows, sleeps) == (3, 120, [2.0])


# --- review follow-ups --------------------------------------------------------------------


def test_missing_workbook_with_saved_state_triggers_a_full_sync(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    cfg = make_cfg(tmp_path)
    api = FakeApi(load_fixture("tickets_day1.json"))
    sync_once(cfg, api)
    cfg.workbook.unlink()  # someone moved or deleted the workbook; the state file is still there
    api.upsert(load_fixture("changes_day2.json"))
    stats = sync_once(cfg, api)
    assert "updated_since" not in api.requests[-1]
    assert (stats.new, stats.rows) == (128, 128)
    assert "tickets.xlsx not found; ignoring saved state, doing a full sync" in caplog.text


def test_token_is_not_forwarded_on_redirects(tmp_path: Path) -> None:
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
    from threading import Thread

    seen: dict[str, str | None] = {}

    class Target(BaseHTTPRequestHandler):
        def do_GET(self) -> None:  # noqa: N802
            seen["authorization"] = self.headers.get("Authorization")
            body = json.dumps({"data": [ticket(1)], "next_page": None}).encode()
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args: object) -> None:
            pass

    target = ThreadingHTTPServer(("127.0.0.1", 0), Target)

    class Redirect(Target):
        def do_GET(self) -> None:  # noqa: N802
            seen["first"] = self.headers.get("Authorization")
            self.send_response(302)
            self.send_header("Location", f"http://localhost:{target.server_port}/api/v1/tickets")
            self.send_header("Content-Length", "0")
            self.end_headers()

    origin = ThreadingHTTPServer(("127.0.0.1", 0), Redirect)
    for server in (target, origin):
        Thread(target=server.serve_forever, daemon=True).start()
    try:
        cfg = make_cfg(tmp_path, base_url=f"http://127.0.0.1:{origin.server_port}/api/v1")
        stats = run_sync(cfg, "secret-token-123", sleep=Sleeps())
    finally:
        for server in (target, origin):
            server.shutdown()
            server.server_close()
    assert seen == {"first": "Bearer secret-token-123", "authorization": None}
    assert stats.rows == 1


def test_bad_next_page_value_is_a_sync_error(tmp_path: Path) -> None:
    def transport(url: str, headers: Headers, timeout: float) -> Reply:
        return 200, {}, json.dumps({"data": [], "next_page": "abc"}).encode()

    with pytest.raises(SyncError, match="next_page is not a page number"):
        run_sync(make_cfg(tmp_path), "t", transport=transport, sleep=Sleeps())


def test_connection_cut_off_mid_body_is_retried_then_reported(tmp_path: Path) -> None:
    import http.client

    api = FakeApi([ticket(1)])
    calls = []

    def cut_once(url: str, headers: Headers, timeout: float) -> Reply:
        calls.append(url)
        if len(calls) == 1:
            raise http.client.IncompleteRead(b"{", 100)
        return api.transport(url, headers, timeout)

    stats = run_sync(make_cfg(tmp_path), DEFAULT_TOKEN, transport=cut_once, sleep=Sleeps())
    assert (stats.retries, stats.rows) == ({"network error": 1}, 1)

    def always_cut(url: str, headers: Headers, timeout: float) -> Never:
        raise http.client.IncompleteRead(b"{", 100)

    with pytest.raises(SyncError, match="network error"):
        run_sync(make_cfg(tmp_path), DEFAULT_TOKEN, transport=always_cut, sleep=Sleeps())
