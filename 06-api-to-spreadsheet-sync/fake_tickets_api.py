"""A small fake ticket API for the demo and the tests. It never touches the internet.

It answers ``GET /api/v1/tickets?updated_since=...&page=N&per_page=M`` with
``{"data": [...], "next_page": N+1 | null}``, sorted by (updated_at, id), the
way many helpdesk and shop APIs do. It can be used two ways:

* in-process: ``FakeApi(...).transport`` is passed straight to ``sync.run_sync``;
* over HTTP on 127.0.0.1: ``serve(api)`` or ``python fake_tickets_api.py --port 8765``.

Faults can be queued to simulate rate limits or outages, e.g.
``api.faults.append((2, 429, {"Retry-After": "1"}))`` fails the next request
for page 2 once.
"""

from __future__ import annotations

import argparse
import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlsplit

HERE = Path(__file__).resolve().parent
DEFAULT_TOKEN = "local-demo-token"  # nosec B105 # synthetic local demo token

Ticket = dict[str, Any]
Headers = dict[str, str]


class FakeApi:
    def __init__(self, tickets: list[Ticket], token: str = DEFAULT_TOKEN) -> None:
        self.tickets = {t["id"]: dict(t) for t in tickets}
        self.token = token
        self.faults: list[tuple[int, int, Headers]] = []  # (page, status, headers)
        self.requests: list[str] = []

    def upsert(self, changes: list[Ticket]) -> None:
        for t in changes:
            self.tickets[t["id"]] = dict(t)

    def handle(self, url: str, headers: Headers) -> tuple[int, Headers, bytes]:
        parts = urlsplit(url)
        self.requests.append(parts.path + ("?" + parts.query if parts.query else ""))
        if headers.get("Authorization") != f"Bearer {self.token}":
            return 401, {}, b'{"error": "invalid token"}'
        if not parts.path.endswith("/tickets"):
            return 404, {}, b'{"error": "not found"}'
        query = parse_qs(parts.query)
        page = int(query.get("page", ["1"])[0])
        per_page = int(query.get("per_page", ["50"])[0])
        for i, (fault_page, status, fault_headers) in enumerate(self.faults):
            if fault_page == page:
                del self.faults[i]
                return status, fault_headers, b'{"error": "simulated"}'
        since = query.get("updated_since", [""])[0]
        rows = sorted(
            (t for t in self.tickets.values() if t["updated_at"] >= since),
            key=lambda t: (t["updated_at"], t["id"]),
        )
        chunk = rows[(page - 1) * per_page : page * per_page]
        next_page = page + 1 if page * per_page < len(rows) else None
        body = json.dumps({"data": chunk, "next_page": next_page}).encode()
        return 200, {"Content-Type": "application/json"}, body

    def transport(self, url: str, headers: Headers, timeout: float) -> tuple[int, Headers, bytes]:
        return self.handle(url, headers)


def serve(api: FakeApi, port: int = 0) -> ThreadingHTTPServer:
    """Start the fake API on 127.0.0.1 in a background thread. Call .shutdown() when done."""

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:  # noqa: N802 (http.server naming)
            status, headers, body = api.handle(self.path, dict(self.headers))
            self.send_response(status)
            for key, value in {"Content-Type": "application/json", **headers}.items():
                self.send_header(key, value)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args: object) -> None:
            pass

    server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


def load_fixture(name: str) -> list[Ticket]:
    tickets: list[Ticket] = json.loads((HERE / "fixtures" / name).read_text(encoding="utf-8"))
    return tickets


def main() -> None:
    parser = argparse.ArgumentParser(description="Serve the fake ticket API on 127.0.0.1.")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--with-changes", action="store_true", help="include the day-2 changes")
    args = parser.parse_args()
    api = FakeApi(load_fixture("tickets_day1.json"))
    if args.with_changes:
        api.upsert(load_fixture("changes_day2.json"))
    server = serve(api, args.port)
    print(f"Fake API on http://127.0.0.1:{server.server_port}/api/v1 (Ctrl+C to stop)")
    try:
        while True:  # time.sleep, unlike Event.wait, reacts to Ctrl+C on Windows too
            time.sleep(1)
    except KeyboardInterrupt:
        server.shutdown()


if __name__ == "__main__":
    main()
