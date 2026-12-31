import csv
import json
import os
import threading
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Iterator
from decimal import Decimal
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Never, TypedDict

import pytest

import demo_pagination as demo
from after import export_orders as after
from before import export_orders as before
from fake_orders_api import FakeOrdersAPI, load_orders

ROOT = Path(__file__).resolve().parent.parent
ORDERS = load_orders()


# Fixed pages by cursor (None = first page)
Pages = dict[str | None, dict[str, Any]]


def scripted(pages: Pages) -> after.Transport:
    """Transport that returns fixed pages by cursor (None = first page)."""
    return lambda cursor, limit: pages[cursor]


def order(n: int) -> dict[str, Any]:
    return dict(ORDERS[n])


def ids(rows: list[dict[str, Any]]) -> list[str]:
    return [row["order_id"] for row in rows]


def no_sleep(seconds: float) -> None:
    pass


# --- The reported bug: same scenario, original vs fixed -------------------


def test_original_script_drops_150_of_250_orders() -> None:
    api = FakeOrdersAPI(ORDERS)
    rows = before.fetch_orders(api)
    assert len(ORDERS) == 250
    assert len(rows) == 100
    assert len(api.calls) == 1  # stopped after the first, capped page
    missing = sorted(set(ids(ORDERS)) - set(ids(rows)))
    assert len(missing) == 150
    assert missing[0] == "ORD-10101" and missing[-1] == "ORD-10250"


def test_fixed_script_exports_all_250_orders() -> None:
    api = FakeOrdersAPI(ORDERS)
    rows = after.fetch_orders(api)
    assert rows == ORDERS  # every order, in API order, unchanged
    assert len(api.calls) == 3
    assert api.calls[0] == (None, 500)


def test_short_page_in_the_middle_is_not_the_end() -> None:
    pages: Pages = {
        None: {"orders": [order(0), order(1)], "next_cursor": "p2"},
        "p2": {"orders": [order(2)], "next_cursor": "p3"},
        "p3": {"orders": [order(3), order(4)], "next_cursor": None},
    }
    assert ids(before.fetch_orders(scripted(pages), page_size=2)) == [
        "ORD-10001",
        "ORD-10002",
        "ORD-10003",
    ]
    assert len(after.fetch_orders(scripted(pages), page_size=2)) == 5


# --- Pagination edge cases -------------------------------------------------


def test_empty_page_in_the_middle_is_followed() -> None:
    pages: Pages = {
        None: {"orders": [], "next_cursor": "p2"},
        "p2": {"orders": [order(0)], "next_cursor": None},
    }
    assert ids(after.fetch_orders(scripted(pages))) == ["ORD-10001"]


def test_no_orders_gives_header_only_csv(tmp_path: Path) -> None:
    rows = after.fetch_orders(scripted({None: {"orders": [], "next_cursor": None}}))
    after.write_csv(rows, tmp_path / "orders.csv")
    assert (tmp_path / "orders.csv").read_text(encoding="utf-8").splitlines() == [",".join(after.COLUMNS)]


def test_repeated_cursor_is_an_error_not_a_loop() -> None:
    pages: Pages = {
        None: {"orders": [order(0)], "next_cursor": "p2"},
        "p2": {"orders": [order(1)], "next_cursor": "p2"},
    }
    with pytest.raises(after.ExportError, match="repeated cursor"):
        after.fetch_orders(scripted(pages))


def test_page_budget_raises_instead_of_returning_partial_data() -> None:
    api = FakeOrdersAPI(ORDERS)
    with pytest.raises(after.ExportError, match="not finished after 2 pages"):
        after.fetch_orders(api, max_pages=2)
    assert len(api.calls) == 2


def test_order_returned_twice_is_an_error() -> None:
    pages: Pages = {
        None: {"orders": [order(0)], "next_cursor": "p2"},
        "p2": {"orders": [order(0)], "next_cursor": None},
    }
    with pytest.raises(after.ExportError, match="returned twice"):
        after.fetch_orders(scripted(pages))


@pytest.mark.parametrize(
    "page",
    [
        [],
        {"orders": None, "next_cursor": None},
        {"orders": []},
        {"orders": [], "next_cursor": 3},
        {"orders": [], "next_cursor": "  "},
        {"orders": ["ORD-10001"], "next_cursor": None},
        {"orders": [{"order_id": "ORD-10001"}], "next_cursor": None},
        {"orders": [{**ORDERS[0], "order_id": 10001}], "next_cursor": None},
    ],
)
def test_malformed_page_is_rejected(page: Any) -> None:
    with pytest.raises(after.ExportError):
        after.fetch_orders(lambda cursor, limit: page)


@pytest.mark.parametrize(
    "kwargs",
    [{"page_size": 0}, {"max_pages": 0}, {"max_pages": True}, {"retries": -1}],
)
def test_invalid_settings_are_rejected(kwargs: dict[str, Any]) -> None:
    with pytest.raises(ValueError):
        after.fetch_orders(FakeOrdersAPI(ORDERS), **kwargs)


# --- Retry on temporary errors ----------------------------------------------


def test_temporary_error_is_retried_with_backoff() -> None:
    api = FakeOrdersAPI(ORDERS, fail_calls={2, 3})
    waits: list[float] = []
    assert after.fetch_orders(api, sleep=waits.append) == ORDERS
    assert waits == [0.5, 1.0]
    assert len(api.calls) == 5
    assert api.calls[1] == api.calls[2] == api.calls[3]  # same page re-requested


def test_persistent_temporary_error_is_raised_after_retries() -> None:
    api = FakeOrdersAPI(ORDERS, fail_calls={1, 2, 3})
    with pytest.raises(ConnectionError):
        after.fetch_orders(api, sleep=no_sleep)
    assert len(api.calls) == 3


def test_other_errors_are_not_retried() -> None:
    calls = []

    def transport(cursor: str | None, limit: int) -> Never:
        calls.append(cursor)
        raise PermissionError("HTTP 401")

    with pytest.raises(PermissionError):
        after.fetch_orders(transport, sleep=no_sleep)
    assert calls == [None]


# --- Real HTTP transport and CLI, against a server on 127.0.0.1 ---------------


class ServerState(TypedDict):
    api: FakeOrdersAPI
    fail_next: int
    body: bytes | None


RunningServer = tuple[str, ServerState]


@pytest.fixture
def server() -> Iterator[RunningServer]:
    """Serve the fake API over HTTP on 127.0.0.1. Yields (base_url, state)."""
    state: ServerState = {"api": FakeOrdersAPI(ORDERS), "fail_next": 0, "body": None}

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            query = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
            if state["fail_next"]:
                state["fail_next"] -= 1
                self.send_error(503)
                return
            cursor = query["cursor"][0] if "cursor" in query else None
            page = state["api"](cursor, int(query["limit"][0]))
            body = state["body"] or json.dumps(page).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args: Any) -> None:
            pass

    httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{httpd.server_address[1]}", state
    httpd.shutdown()
    httpd.server_close()


def test_http_transport_retries_503_and_exports_all(server: RunningServer) -> None:
    base_url, state = server
    state["fail_next"] = 1
    rows = after.fetch_orders(after.http_transport(base_url), sleep=no_sleep)
    assert rows == ORDERS


def test_http_transport_invalid_json_is_an_export_error(server: RunningServer) -> None:
    base_url, state = server
    state["body"] = b"<html>maintenance</html>"
    with pytest.raises(after.ExportError, match="invalid JSON"):
        after.fetch_orders(after.http_transport(base_url))


def test_cli_writes_complete_csv(server: RunningServer, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    base_url, _ = server
    out = tmp_path / "orders.csv"
    assert after.main(["--base-url", base_url, "--out", str(out)]) == 0
    with out.open(encoding="utf-8", newline="") as stream:
        assert list(csv.DictReader(stream)) == ORDERS
    assert "exported 250 orders" in capsys.readouterr().out


def test_cli_failure_exits_1_and_writes_nothing(
    server: RunningServer, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    base_url, _ = server
    out = tmp_path / "orders.csv"
    argv = ["--base-url", base_url, "--out", str(out), "--max-pages", "1"]
    assert after.main(argv) == 1
    assert not out.exists()
    assert "no CSV written" in capsys.readouterr().err


def test_original_cli_shows_the_bug(server: RunningServer, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    base_url, _ = server
    out = tmp_path / "orders.csv"
    assert before.main(["--base-url", base_url, "--out", str(out)]) == 0
    assert "exported 100 orders" in capsys.readouterr().out


def test_connect_and_read_timeouts_are_retried(server: RunningServer, monkeypatch: pytest.MonkeyPatch) -> None:
    base_url, _ = server
    real_urlopen = urllib.request.urlopen
    failures = [
        urllib.error.URLError(TimeoutError("timed out")),  # connect timeout
        TimeoutError("The read operation timed out"),  # read timeout
    ]

    def flaky_urlopen(*args: Any, **kwargs: Any) -> Any:
        if failures:
            raise failures.pop(0)
        return real_urlopen(*args, **kwargs)

    monkeypatch.setattr(urllib.request, "urlopen", flaky_urlopen)
    waits: list[float] = []
    rows = after.fetch_orders(after.http_transport(base_url), sleep=waits.append)
    assert rows == ORDERS
    assert waits == [0.5, 1.0]


def test_connection_refused_is_not_retried(monkeypatch: pytest.MonkeyPatch) -> None:
    calls = []

    def refused(*args: Any, **kwargs: Any) -> Never:
        calls.append(args)
        raise urllib.error.URLError(ConnectionRefusedError("refused"))

    monkeypatch.setattr(urllib.request, "urlopen", refused)
    with pytest.raises(urllib.error.URLError):
        after.fetch_orders(after.http_transport("http://127.0.0.1:9"), sleep=no_sleep)
    assert len(calls) == 1


def test_failed_write_keeps_old_csv_and_leaves_no_temp_file(tmp_path: Path) -> None:
    out = tmp_path / "orders.csv"
    out.write_text("yesterday's export\n", encoding="utf-8")

    def rows_then_crash() -> Iterator[dict[str, Any]]:
        yield ORDERS[0]
        raise OSError("disk full")

    with pytest.raises(OSError, match="disk full"):
        after.write_csv(rows_then_crash(), out)
    assert out.read_text(encoding="utf-8") == "yesterday's export\n"
    assert [p.name for p in tmp_path.iterdir()] == ["orders.csv"]


def test_cli_locked_output_file_exits_1(
    server: RunningServer, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    base_url, _ = server
    out = tmp_path / "orders.csv"
    out.write_text("yesterday's export\n", encoding="utf-8")

    def locked(src: str, dst: Path) -> Never:
        raise PermissionError(f"{dst} is open in another program")

    monkeypatch.setattr(os, "replace", locked)
    assert after.main(["--base-url", base_url, "--out", str(out)]) == 1
    assert "no CSV written" in capsys.readouterr().err
    assert out.read_text(encoding="utf-8") == "yesterday's export\n"
    assert [p.name for p in tmp_path.iterdir()] == ["orders.csv"]


def test_cli_missing_output_folder_exits_1(
    server: RunningServer, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    base_url, _ = server
    out = tmp_path / "no-such-folder" / "orders.csv"
    assert after.main(["--base-url", base_url, "--out", str(out)]) == 1
    assert "no CSV written" in capsys.readouterr().err
    assert list(tmp_path.iterdir()) == []


# --- Demo output and README numbers ------------------------------------------

EXPECTED = {
    "api_orders": 250,
    "api_eur": Decimal("31811.38"),
    "before_orders": 100,
    "before_eur": Decimal("12863.93"),
    "before_requests": 1,
    "after_orders": 250,
    "after_eur": Decimal("31811.38"),
    "after_requests": 3,
    "missing_orders": 150,
    "missing_eur": Decimal("18947.45"),
    "missing_first": "ORD-10101",
    "missing_last": "ORD-10250",
    "retry_orders": 250,
    "retry_requests": 4,
}


def test_demo_numbers(tmp_path: Path) -> None:
    assert demo.run(tmp_path / "out") == EXPECTED


def test_committed_sample_output_matches_a_fresh_demo_run(tmp_path: Path) -> None:
    demo.run(tmp_path / "out")
    for name in ("before_orders.csv", "after_orders.csv", "summary.txt"):
        fresh = (tmp_path / "out" / name).read_text(encoding="utf-8")
        committed = (ROOT / "sample_output" / name).read_text(encoding="utf-8")
        assert fresh == committed, name


def test_demo_refuses_a_non_empty_output_directory(tmp_path: Path) -> None:
    (tmp_path / "keep.txt").write_text("x", encoding="utf-8")
    assert demo.main([str(tmp_path)]) == 1
    assert [p.name for p in tmp_path.iterdir()] == ["keep.txt"]


@pytest.mark.parametrize(
    "text",
    [
        "250 orders",
        "exported 100",
        "exports all 250",
        "150 orders",
        "EUR 18,947.45",
        "EUR 31,811.38",
        "EUR 12,863.93",
        "ORD-10101 to ORD-10250",
        "1 API request",
        "3 API requests",
        "4 requests",
    ],
)
def test_readme_quotes_the_tested_numbers(text: str) -> None:
    readme = " ".join((ROOT / "README.md").read_text(encoding="utf-8").split())
    assert text in readme


@pytest.mark.skipif(os.name != "posix", reason="POSIX file modes only")
def test_written_csv_has_normal_file_permissions(tmp_path: Path) -> None:
    mask = os.umask(0)
    os.umask(mask)
    target = tmp_path / "orders.csv"
    after.write_csv([], target)
    assert target.stat().st_mode & 0o777 == 0o666 & ~mask
