"""Run the briefs for six invented companies against a local web server.

    python demo.py [output_folder]

Page downloads, retries and the headless browser are real. The model replies are
hand-written in sites/model_replies.json, so no API key is needed and nothing is sent out.
"""

from __future__ import annotations

import asyncio
import json
import os
import re
import sys
import threading
from collections import Counter
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import httpx
from playwright.async_api import TimeoutError as PlaywrightTimeoutError
from playwright.async_api import async_playwright

from briefs import Brief, ModelReply, Page, Render, Runner

SITES = Path(__file__).parent / "sites"
COMPANIES = sorted(path.name for path in SITES.iterdir() if path.is_dir())
FAILS_FIRST = {"/harborline/": 2}
ALWAYS_FAILS = "/olive-and-oak/"


def load_pages() -> dict[str, bytes]:
    """All demo pages by address, read up front so a request never touches the disk."""
    pages = {f"/{f.parent.name}/{f.stem}": f.read_bytes() for f in SITES.glob("*/*.html")}
    return {key.removesuffix("index"): body for key, body in pages.items()}


def start_server() -> ThreadingHTTPServer:
    pages = load_pages()
    seen: Counter[str] = Counter()

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:  # noqa: N802 (name set by the standard library)
            seen[self.path] += 1
            if self.path.startswith(ALWAYS_FAILS):
                status, body = 500, b"broken"
            elif seen[self.path] <= FAILS_FIRST.get(self.path, 0):
                status, body = 503, b"busy"
            elif self.path not in pages:
                status, body = 404, b"not found"
            else:
                status, body = 200, pages[self.path]
            self.send_response(status)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args: object) -> None:
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


class RecordedModel:
    """Stands in for a real provider and returns the prepared replies."""

    def __init__(self) -> None:
        self.replies = json.loads((SITES / "model_replies.json").read_text(encoding="utf-8"))

    async def extract(self, company: str, pages: list[Page]) -> ModelReply:
        return ModelReply.model_validate(self.replies[company])


@asynccontextmanager
async def chromium() -> AsyncIterator[Render]:
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(
            executable_path=os.environ.get("CHROMIUM_PATH") or None
        )

        async def render(url: str) -> str:
            page = await browser.new_page()
            try:
                await page.goto(url, wait_until="domcontentloaded", timeout=15_000)
                try:  # a chat widget or tracker can keep the network busy forever
                    await page.wait_for_load_state("networkidle", timeout=3_000)
                except PlaywrightTimeoutError:
                    pass  # use what is on screen by now
                return await page.content()
            finally:
                await page.close()

        try:
            yield render
        finally:
            await browser.close()


async def run_demo() -> list[Brief]:
    server = start_server()
    base = f"http://127.0.0.1:{server.server_port}"
    try:
        async with httpx.AsyncClient(timeout=10, trust_env=False) as client, chromium() as render:
            runner = Runner(
                client,
                RecordedModel(),
                render,
                backoff=0.05,
                usd_per_million_in=1.0,  # example prices, set your provider's real ones
                usd_per_million_out=5.0,
            )
            return await runner.run({name: f"{base}/{name}" for name in COMPANIES})
    finally:
        server.shutdown()
        server.server_close()


def summary(briefs: list[Brief]) -> str:
    lines = []
    for brief in briefs:
        lines.append(
            f"{brief.company}: {brief.status}, {len(brief.facts)} kept, "
            f"{len(brief.dropped)} dropped, {brief.retries} retries, "
            f"browser for {len(brief.rendered_pages)} pages, ${brief.cost_usd:.6f}"
        )
        lines += [f"    dropped: {fact.claim} ({fact.reason})" for fact in brief.dropped]
        if brief.error:
            lines.append(f"    skipped: {brief.failed_pages.get('/', brief.error)}")
    kept = [fact for brief in briefs for fact in brief.facts]
    done = sum(brief.status == "ok" for brief in briefs)
    repaired = sum(fact.match == "repaired" for fact in kept)
    lines.append(
        f"total: {done} of {len(briefs)} companies done, {len(kept)} facts kept "
        f"({repaired} with the quote replaced by the real sentence), "
        f"{sum(len(b.dropped) for b in briefs)} dropped, ${sum(b.cost_usd for b in briefs):.6f}"
    )
    return "\n".join(lines) + "\n"


def main() -> None:
    output = Path(sys.argv[1] if len(sys.argv) > 1 else "my_output")
    output.mkdir(parents=True, exist_ok=True)
    briefs = asyncio.run(run_demo())
    data = json.dumps([b.model_dump(mode="json") for b in briefs], indent=2, ensure_ascii=False)
    data = re.sub(r"http://127\.0\.0\.1:\d+", "http://demo.local", data)
    (output / "briefs.json").write_text(data + "\n", encoding="utf-8", newline="\n")
    (output / "run_log.txt").write_text(summary(briefs), encoding="utf-8", newline="\n")
    print(summary(briefs), end="")


if __name__ == "__main__":
    main()
