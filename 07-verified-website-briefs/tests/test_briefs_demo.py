import asyncio
import json
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

import demo_briefs as demo

FOLDER = Path(demo.__file__).parent


@pytest.mark.external
def test_demo_reproduces_the_committed_output_and_readme(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(sys, "argv", ["demo_briefs.py", str(tmp_path)])
    demo.main()
    capsys.readouterr()
    for name in ("run_log.txt", "briefs.json"):
        fresh = (tmp_path / name).read_text(encoding="utf-8")
        assert fresh == (FOLDER / "sample_output" / name).read_text(encoding="utf-8")
    log = (tmp_path / "run_log.txt").read_text(encoding="utf-8")
    assert log in (FOLDER / "README.md").read_text(encoding="utf-8")


def test_every_kept_sentence_is_really_on_its_page() -> None:
    briefs = json.loads((FOLDER / "sample_output" / "briefs.json").read_text(encoding="utf-8"))
    facts = [(b["company"], f) for b in briefs for f in b["facts"]]
    assert len(facts) == 10
    for company, fact in facts:
        name = "about.html" if fact["url"].endswith("/about") else "index.html"
        assert fact["sentence"] in (FOLDER / "sites" / company / name).read_text(encoding="utf-8")


@pytest.mark.external
def test_page_that_never_stops_loading_is_still_read() -> None:
    html = b"""<body><div id="app"></div><script>
    document.getElementById("app").innerHTML = "<p>Text written by JavaScript.</p>";
    setInterval(() => fetch("/poll"), 100);
    </script></body>"""

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:  # noqa: N802
            self.send_response(200)
            self.send_header("Content-Type", "text/html")
            self.send_header("Content-Length", str(len(html)))
            self.end_headers()
            self.wfile.write(html)

        def log_message(self, *args: object) -> None:
            pass

    async def render(url: str) -> str:
        async with demo.chromium() as browser:
            return await browser(url)

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        content = asyncio.run(render(f"http://127.0.0.1:{server.server_port}/"))
    finally:
        server.shutdown()
        server.server_close()
    assert "Text written by JavaScript." in content
