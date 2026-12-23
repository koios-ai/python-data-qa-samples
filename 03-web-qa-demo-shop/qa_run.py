"""Scripted browser QA run on the Fernbrook Demo Shop, written as ten declarative checks.

Usage:
    python qa_run.py                     # seeded shop -> qa_output/seeded/
    python qa_run.py --target fixed      # fixed copy  -> qa_output/retest-after-fixes/
    python qa_run.py --channel msedge    # use installed Microsoft Edge instead of Chromium
    python qa_run.py --out NEW_FOLDER

The output folder must be new or empty; existing files are never overwritten.

The shop is served from a local folder on 127.0.0.1 only. The browser is
Playwright's bundled Chromium, or the binary named in QA_CHROMIUM_PATH, or an
installed channel such as msedge. Output: QA_REPORT.md, results.json,
REGRESSION_CHECKLIST.md and annotated screenshots.
"""

from __future__ import annotations

import argparse
import functools
import http.server
import json
import threading
import time
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any

from qa_core import (
    VIEWPORTS,
    CheckSpec,
    Outcome,
    check_record,
    derive_bugs,
    horizontal_fit,
    is_valid_quantity_line,
    launch_options,
    make_registry,
    render_checklist,
    render_report,
    summarize,
    summary_sentence,
)

if TYPE_CHECKING:
    from collections.abc import Iterator

    from playwright.sync_api import Browser, BrowserContext, Page

HERE = Path(__file__).resolve().parent
SITE = "Fernbrook Demo Shop"
TARGETS = {
    "seeded": {
        "folder": "demo-shop",
        "out": "qa_output/seeded",
        "title": f"QA report: {SITE}",
        "label": "demo-shop/ (four bugs seeded on purpose)",
    },
    "fixed": {
        "folder": "demo-shop-fixed",
        "out": "qa_output/retest-after-fixes",
        "title": f"Retest after fixes: {SITE}",
        "label": "demo-shop-fixed/ (same shop with the five reported bugs fixed)",
    },
}
SCOPE = [
    ("Flows: product search, basket (add item, change quantity), newsletter sign-up, "
    "footer links, basket layout on a phone-sized screen."),
    ("Checks are scripted with Playwright and run in a real browser engine. "
    "AI coding tools did most of the implementation of the checks and the report "
    "template; every result below is generated from the recorded run."),
    "Each check starts from a fresh browser context, so one failure cannot hide another.",
]
LIMITATIONS = [
    ("The Fernbrook Demo Shop was built for this sample, with bugs seeded on purpose. "
    "It is not a client site."),
    "Phone results use viewport and touch emulation in a desktop browser engine, not real devices.",
    "One browser engine per run. Other browsers are not covered unless requested.",
    "No security, load, accessibility audit or payment testing.",
    "Checkout itself is out of scope: the demo shop stops at the checkout button.",
]

CHECKS, check = make_registry()

ANNOTATE = """([sel, label, side]) => {
  const r = document.querySelector(sel).getBoundingClientRect();
  // Keep the marker inside the page width: a marker wider than a phone screen
  // would make the mobile browser zoom out and move the layout.
  const right = Math.min(r.right + 6, document.documentElement.clientWidth - 2);
  const box = document.createElement('div');
  box.className = 'qa-mark';
  Object.assign(box.style, {position: 'absolute', left: (r.left + scrollX - 6) + 'px',
    top: (r.top + scrollY - 6) + 'px', width: (right - r.left + 6) + 'px',
    height: (r.height + 12) + 'px', border: '4px solid #e5262f', borderRadius: '10px',
    zIndex: 9999, pointerEvents: 'none', boxSizing: 'border-box'});
  const tag = document.createElement('div');
  tag.className = 'qa-mark';
  tag.textContent = label;
  Object.assign(tag.style, {position: 'absolute', padding: '3px 10px', borderRadius: '8px',
    background: '#e5262f', color: '#fff', font: '700 15px Arial, sans-serif',
    zIndex: 10000, pointerEvents: 'none'});
  document.body.append(box, tag);
  const w = tag.offsetWidth, h = tag.offsetHeight, midY = r.top + r.height / 2 - h / 2;
  const pos = {above: [r.left - 6, r.top - h - 10], below: [r.left - 6, r.bottom + 10],
    left: [r.left - w - 14, midY], right: [right + 14, midY],
    inside: [right - w - 12, midY]}[side];
  tag.style.left = (pos[0] + scrollX) + 'px';
  tag.style.top = (pos[1] + scrollY) + 'px';
}"""

CLIP = """([sel, pad]) => {
  const rects = [document.querySelector(sel), ...document.querySelectorAll('.qa-mark')]
    .map(e => e.getBoundingClientRect());
  const maxX = document.documentElement.clientWidth;
  const x0 = Math.max(0, Math.min(...rects.map(r => r.left)) - pad);
  const x1 = Math.min(maxX, Math.max(...rects.map(r => r.right)) + pad);
  const y0 = Math.max(0, Math.min(...rects.map(r => r.top)) + scrollY - pad);
  const y1 = Math.max(...rects.map(r => r.bottom)) + scrollY + pad;
  return {x: x0 + scrollX, y: y0, width: x1 - x0, height: y1 - y0};
}"""


# --------------------------------------------------------------------- checks


@check(
    id="C1",
    area="Search",
    title="Typing 'snake' filters the product grid",
    viewport="desktop",
    steps=["Open the shop.", "Type snake into 'Search plants'."],
    expected="Only 'Snake plant' is listed.",
    severity="Medium",
    bug_title="Search does not filter the product grid",
    impact="Visitors cannot find a plant by name and may leave.",
)
def search_filters_grid(page: Page) -> Outcome:
    page.fill("#search", "snake")
    names = page.locator(".card h3").all_inner_texts()
    observed = f"Listed: {', '.join(names) or 'nothing'}"
    if names == ["Snake plant"]:
        return Outcome(True, observed)
    return Outcome(
        False,
        observed,
        f"The grid shows: {', '.join(names) or 'nothing'}.",
        mark="#grid",
        clip="#grid",
    )


@check(
    id="C2",
    area="Basket",
    title="Adding one item updates the total",
    viewport="desktop",
    steps=["Open the shop.", "Click 'Add to basket' on Monstera deliciosa."],
    expected="The basket total shows €24.00.",
    severity="High",
    bug_title="Basket total is wrong after adding an item",
    impact="Customers see a wrong price before checkout.",
)
def add_item_updates_total(page: Page) -> Outcome:
    page.locator('.card[data-id="monstera"] button').click()
    total = page.inner_text("#total")
    if total == "€24.00":
        return Outcome(True, f"Total {total}")
    return Outcome(False, f"Total {total}", f"Total shows {total}.", mark="#total", clip="#cart")


@check(
    id="C3",
    area="Basket",
    title="Changing the quantity to 2 updates the total",
    viewport="desktop",
    steps=[
        "Open the shop.",
        "Click 'Add to basket' on Monstera deliciosa.",
        "In 'Your basket', change its quantity from 1 to 2.",
    ],
    expected="The line and the basket total both show €48.00.",
    severity="High",
    bug_title="Total does not update when the quantity changes",
    impact="Customers see a wrong total right before checkout; likely to cause "
    "abandoned orders and support tickets.",
)
def quantity_change_updates_total(page: Page) -> Outcome:
    page.locator('.card[data-id="monstera"] button').click()
    page.fill('.line[data-id="monstera"] input', "2")
    line = page.inner_text('.line[data-id="monstera"] .sub')
    total = page.inner_text("#total")
    observed = f"Line {line}, total {total}"
    if line == total == "€48.00":
        return Outcome(True, observed)
    return Outcome(
        False,
        observed,
        f"The line shows {line}, but the total stays at {total}.",
        mark="#total",
        clip="#cart",
        tag="left",
    )


def _subscribe(page: Page, value: str) -> str:
    page.fill("#email", value)
    page.click("#subscribe")
    return page.inner_text("#msg")


@check(
    id="C4",
    area="Newsletter",
    title="A valid email address is accepted",
    viewport="desktop",
    steps=["Scroll to 'Plant care tips, monthly'.", "Enter you@example.com.", "Click Subscribe."],
    expected="A success message confirms the subscription.",
    severity="Medium",
    bug_title="Valid email addresses are rejected",
    impact="Interested visitors cannot join the mailing list.",
)
def valid_email_accepted(page: Page) -> Outcome:
    msg = _subscribe(page, "you@example.com")
    if "subscribed" in msg:
        return Outcome(True, f'Message: "{msg}"')
    return Outcome(False, f'Message: "{msg}"', f'Message: "{msg}"', mark="#msg", clip="#news")


@check(
    id="C5",
    area="Newsletter",
    title="An empty email address is rejected",
    viewport="desktop",
    steps=["Scroll to 'Plant care tips, monthly'.", "Leave the field empty.", "Click Subscribe."],
    expected="An error asks for a valid email address.",
    severity="Low",
    bug_title="Empty sign-up is accepted",
    impact="Empty records enter the mailing list.",
)
def empty_email_rejected(page: Page) -> Outcome:
    msg = _subscribe(page, "")
    if "valid email" in msg:
        return Outcome(True, f'Message: "{msg}"')
    return Outcome(False, f'Message: "{msg}"', f'Message: "{msg}"', mark="#msg", clip="#news")


@check(
    id="C6",
    area="Newsletter",
    title="An address without a domain ('name@') is rejected",
    viewport="desktop",
    steps=["Scroll to 'Plant care tips, monthly'.", "Enter name@ (no domain).", "Click Subscribe."],
    expected="An error asks for a valid email address.",
    severity="Medium",
    bug_title="Incomplete email addresses are accepted",
    impact="Invalid addresses enter the mailing list; the welcome email bounces "
    "and the subscriber is lost.",
)
def incomplete_email_rejected(page: Page) -> Outcome:
    msg = _subscribe(page, "name@")
    if "valid email" in msg:
        return Outcome(True, f'Message: "{msg}"')
    return Outcome(
        False,
        f'Message: "{msg}"',
        f'The success message appears: "{msg}"',
        mark="#msg",
        clip="#news",
        tag="inside",
    )


def _follow_footer_link(page: Page, name: str) -> tuple[str, int | None]:
    link = page.locator("footer a", has_text=name)
    href = link.get_attribute("href") or ""
    with page.expect_navigation() as nav:
        link.click()
    status = nav.value.status if nav.value else None
    page.go_back()
    return href, status


@check(
    id="C7",
    area="Links",
    title="Footer link 'FAQ' opens its page",
    viewport="desktop",
    steps=["Scroll to the footer.", "Click 'FAQ'."],
    expected="The FAQ page opens (HTTP 200).",
    severity="Low",
    bug_title="'FAQ' link leads to a missing page",
    impact="Visitors cannot find answers and contact support instead.",
)
def faq_link_opens(page: Page) -> Outcome:
    href, status = _follow_footer_link(page, "FAQ")
    observed = f"HTTP {status} for {href}"
    if status == 200:
        return Outcome(True, observed)
    return Outcome(
        False,
        observed,
        f"HTTP {status}: page not found ({href}).",
        mark='footer a[href="faq.html"]',
        clip="footer",
    )


@check(
    id="C8",
    area="Links",
    title="Footer link 'Shipping & returns' opens its page",
    viewport="desktop",
    steps=["Scroll to the footer.", "Click 'Shipping & returns'."],
    expected="The shipping and returns policy opens (HTTP 200).",
    severity="Low",
    bug_title="'Shipping & returns' link leads to a missing page",
    impact="Buyers cannot check delivery costs or return rules, a common reason "
    "to leave before paying.",
)
def shipping_link_opens(page: Page) -> Outcome:
    href, status = _follow_footer_link(page, "Shipping & returns")
    observed = f"HTTP {status} for {href}"
    if status == 200:
        return Outcome(True, observed)
    return Outcome(
        False,
        observed,
        f"HTTP {status}: page not found ({href}).",
        mark='footer a[href="shipping.html"]',
        clip="footer",
    )


@check(
    id="C9",
    area="Mobile",
    title="'Go to checkout' fits on a 375 px wide screen",
    viewport="phone",
    steps=[
        "Open the shop on a 375 px wide phone screen.",
        "Tap 'Add to basket' on Golden pothos.",
        "Scroll to 'Your basket'.",
    ],
    expected="'Go to checkout' is fully visible and tappable.",
    severity="High",
    bug_title="Checkout button is cut off on phones",
    impact="Phone visitors cannot read or comfortably tap the button that starts checkout.",
)
def checkout_fits_phone(page: Page) -> Outcome:
    page.locator('.card[data-id="pothos"] button').tap()
    page.locator("#cart").scroll_into_view_if_needed()
    button = page.locator("#checkout").bounding_box()
    panel = page.locator("#cart").bounding_box()
    # The basket panel clips its content, so the visible edge is the nearer of
    # the panel's right edge and the screen's right edge.
    if button is None or panel is None:
        raise RuntimeError("the checkout button or the basket panel is not visible")
    edge = min(VIEWPORTS["phone"]["width"], panel["x"] + panel["width"])
    fits, share = horizontal_fit(button["x"], button["width"], edge)
    right = button["x"] + button["width"]
    observed = (
        f"Button spans x={button['x']:.0f} to {right:.0f} px, visible area ends at "
        f"{edge:.0f} px; {share}% of the button is visible"
    )
    if fits:
        return Outcome(True, observed)
    return Outcome(
        False,
        observed,
        f"Only {share}% of the button is visible; its label is cut off.",
        mark="#checkout",
        clip="#cart",
        tag="below",
    )


@check(
    id="C10",
    area="Basket",
    title="The quantity box accepts only whole numbers of 1 or more",
    viewport="desktop",
    steps=[
        "Open the shop.",
        "Click 'Add to basket' on Monstera deliciosa.",
        "In 'Your basket', enter 0 as the quantity and click outside the box.",
        "Repeat with 1.5, then with -1.",
    ],
    expected="Each entry is corrected to a whole number of 1 or more, and the line "
    "price matches the quantity shown (€24.00 per plant).",
    severity="Medium",
    bug_title="Quantity box accepts 0, negative and decimal values",
    impact="Orders with impossible quantities or negative amounts can reach checkout, "
    "and the line price disagrees with the quantity the customer sees.",
)
def quantity_is_whole_number(page: Page) -> Outcome:
    page.locator('.card[data-id="monstera"] button').click()
    box = page.locator('.line[data-id="monstera"] input')
    seen, wrong = [], []
    for entry in ("0", "1.5", "-1"):
        box.fill(entry)
        box.blur()
        shown = box.input_value()
        line = page.inner_text('.line[data-id="monstera"] .sub')
        seen.append(f"{entry} -> box {shown}, line {line}")
        if not is_valid_quantity_line(shown, line, unit_price=24):
            wrong.append(f"{entry} gives box {shown} and line {line}")
    observed = "; ".join(seen)
    if not wrong:
        return Outcome(True, observed)
    return Outcome(
        False,
        observed,
        "Accepted without correction: " + "; ".join(wrong) + ".",
        mark='.line[data-id="monstera"]',
        clip="#cart",
        tag="right",
    )


# --------------------------------------------------------------------- runner


class _QuietHandler(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *args: object) -> None:
        pass


@contextmanager
def serve(folder: Path) -> Iterator[str]:
    """Serve a folder on 127.0.0.1 with a free port; yield the base URL."""
    handler = functools.partial(_QuietHandler, directory=str(folder))
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_address[1]}/"
    finally:
        server.shutdown()
        server.server_close()


def _new_context(browser: Browser, viewport: str) -> BrowserContext:
    vp = VIEWPORTS[viewport]
    kwargs: dict[str, Any] = {"viewport": {"width": vp["width"], "height": vp["height"]}, "device_scale_factor": 2}
    if viewport == "phone":
        kwargs.update(is_mobile=True, has_touch=True)
    context = browser.new_context(**kwargs)
    context.set_default_timeout(10_000)
    return context


def _evidence(page: Page, spec: CheckSpec, outcome: Outcome, shots: Path) -> str | None:
    if not outcome.mark:
        return None
    page.evaluate("window.scrollTo(0, 0)")
    page.locator(outcome.clip or outcome.mark).scroll_into_view_if_needed()
    page.evaluate(ANNOTATE, [outcome.mark, spec.id, outcome.tag])
    clip = page.evaluate(CLIP, [outcome.clip or outcome.mark, 24])
    name = f"{spec.id}-{spec.area.lower()}.png"
    page.screenshot(path=shots / name, clip=clip, full_page=True)
    return f"screenshots/{name}"


def run_suite(target: str = "seeded", out: Path | None = None, channel: str | None = None) -> dict[str, Any]:
    """Run every registered check against a target and write the deliverables."""
    cfg = TARGETS[target]
    out = Path(out) if out else HERE / cfg["out"]
    if out.exists() and any(out.iterdir()):
        raise FileExistsError(
            f"{out} is not empty. Choose a new folder with --out; existing files are kept."
        )
    from playwright.sync_api import sync_playwright

    shots = out / "screenshots"
    shots.mkdir(parents=True, exist_ok=True)
    started = time.perf_counter()
    rows = []
    with serve(HERE / cfg["folder"]) as base, sync_playwright() as pw:
        browser = pw.chromium.launch(**launch_options(channel))
        engine = "Microsoft Edge" if channel == "msedge" else "Chromium"
        browser_label = f"{engine} {browser.version}"
        for viewport in VIEWPORTS:
            context = _new_context(browser, viewport)
            page = context.new_page()
            page.goto(base)
            page.screenshot(path=shots / f"overview-{viewport}.png")
            context.close()
        for spec in CHECKS:
            context = _new_context(browser, spec.viewport)
            page = context.new_page()
            try:
                page.goto(base)
                outcome = spec.run(page)
                row = check_record(spec, outcome)
                if not outcome.passed:
                    row["screenshot"] = _evidence(page, spec, outcome, shots)
            except Exception as exc:  # one broken check must not stop the run
                row = check_record(spec, None, f"{type(exc).__name__}: {exc}".splitlines()[0])
            finally:
                context.close()
            rows.append(row)
        browser.close()
    results = {
        "title": cfg["title"],
        "site": "The Fernbrook Demo Shop was built for this sample. Four bugs were "
        "seeded on purpose. It is not a client site. All data is synthetic.",
        "target": target,
        "target_label": cfg["label"],
        "run_at": datetime.now(UTC).strftime("%Y-%m-%d %H:%M UTC"),
        "duration_seconds": round(time.perf_counter() - started, 1),
        "browser": browser_label,
        "viewports": [v["label"] for v in VIEWPORTS.values()],
        "scope": SCOPE,
        "limitations": LIMITATIONS,
        "summary": summarize(rows),
        "checks": rows,
        "bugs": derive_bugs(rows),
    }
    write_outputs(results, out)
    return results


def write_outputs(results: dict[str, Any], out: Path) -> None:
    out.mkdir(parents=True, exist_ok=True)
    text = json.dumps(results, indent=2, ensure_ascii=False) + "\n"
    (out / "results.json").write_text(text, encoding="utf-8")
    (out / "QA_REPORT.md").write_text(render_report(results), encoding="utf-8")
    (out / "REGRESSION_CHECKLIST.md").write_text(render_checklist(CHECKS, SITE), encoding="utf-8")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--target", choices=sorted(TARGETS), default="seeded")
    parser.add_argument("--out", type=Path, help="output folder (default depends on target)")
    parser.add_argument("--channel", help="installed browser channel, for example msedge")
    args = parser.parse_args(argv)
    try:
        results = run_suite(args.target, args.out, args.channel)
    except FileExistsError as exc:
        print(f"Stopped: {exc}")
        return 1
    out = args.out or HERE / TARGETS[args.target]["out"]
    print(f"{summary_sentence(results['summary'])} Run time {results['duration_seconds']} s.")
    for bug in results["bugs"]:
        print(f"  {bug['id']} {bug['severity']:<6} {bug['title']}")
    report = (Path(out) / "QA_REPORT.md").resolve()
    print(f"Report: {report.relative_to(HERE) if report.is_relative_to(HERE) else report}")
    return 2 if results["summary"]["errors"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
