import asyncio

import httpx
import pytest

from briefs import (
    DroppedFact,
    Fact,
    ModelReply,
    Page,
    ProposedFact,
    Runner,
    check_fact,
    find_support,
    needs_browser,
    page_text,
)

TEXT = (
    "Brightloom sells made-to-measure curtains for rental apartments. "
    "We supply 85 offices in Hamburg.\n"
    "We do not ship outside the European Union.\n"
    "We are hiring two pattern cutters for our new studio in Porto."
)
LONG = "<p>" + "Acme makes blue steel shelves for small workshops in Ghent. " * 6 + "</p>"


def test_page_text_drops_menus_banners_footers_and_scripts():
    html = (
        "<nav><p>Menu</p></nav><div id='cookie-banner'><p>We use cookies</p></div>"
        "<div class='newsletter box'><p>Sign up</p></div><script>var x = 'code'</script>"
        "<main><h1>Acme</h1><p>Blue  <b>steel</b>\n shelves.</p></main><footer><p>2026</p></footer>"
    )
    assert page_text(html) == "Acme\nBlue steel shelves."


def test_nested_blocks_are_read_once():
    assert page_text("<ul><li><p>One line</p></li><li>Two</li></ul>") == "One line\nTwo"


def test_needs_browser_looks_at_readable_text_not_html_size():
    app = "<div id='app'></div><script>" + "x" * 50_000 + "</script>"
    banner = "<div class='cookie-consent'><p>" + "We value your privacy. " * 40 + "</p></div>"
    assert needs_browser(app)
    assert needs_browser(app + banner)
    assert not needs_browser(LONG)


def test_exact_quote_ignores_case_spacing_and_quote_marks():
    sentence, match = find_support("we supply  85 offices", TEXT)
    assert (sentence, match) == ("We supply 85 offices in Hamburg.", "exact")


def test_paraphrase_is_replaced_by_the_real_sentence():
    sentence, match = find_support("Company is hiring two pattern cutters, new Porto studio", TEXT)
    assert sentence == "We are hiring two pattern cutters for our new studio in Porto."
    assert match == "repaired"


@pytest.mark.parametrize(
    "quote",
    [
        "Brightloom raised a seed round led by a Lisbon fund.",
        "We supply 850 offices in Hamburg.",
        "We ship outside the European Union.",
        "ship outside the European Union",
        "",
        "...",
    ],
)
def test_unsupported_quotes_find_nothing(quote):
    assert find_support(quote, TEXT) is None


def proposed(claim, quote, page="/"):
    return ProposedFact(category="sells", claim=claim, quote=quote, page=page)


PAGES = {"/": Page(path="/", url="https://example.com/", text=TEXT, rendered=False)}


def test_kept_fact_carries_the_sentence_and_url():
    fact = check_fact(proposed("Supplies 85 offices", "We supply 85 offices"), PAGES)
    assert isinstance(fact, Fact)
    assert fact.sentence == "We supply 85 offices in Hamburg."
    assert str(fact.url) == "https://example.com/"


def test_claim_with_a_number_missing_from_its_sentence_is_dropped():
    fact = check_fact(proposed("Supplies 100 offices", "We supply 85 offices in Hamburg."), PAGES)
    assert isinstance(fact, DroppedFact)
    assert "number" in fact.reason


def test_page_that_was_not_read_is_dropped():
    fact = check_fact(proposed("x", "We supply 85 offices", "/press"), PAGES)
    assert isinstance(fact, DroppedFact)


class OneFact:
    async def extract(self, company, pages):
        quote = "Acme makes blue steel shelves for small workshops in Ghent."
        fact = ProposedFact(category="sells", claim="Shelves", quote=quote, page="/")
        return ModelReply(facts=[fact], tokens_in=1000, tokens_out=100)


def run(handler, companies, model=None, **options):
    waits = []

    async def sleep(seconds):
        waits.append(seconds)

    async def render(url):
        return LONG

    async def go():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            runner = Runner(client, model or OneFact(), render, sleep=sleep, **options)
            return await runner.run(companies)

    return asyncio.run(go()), waits


def test_busy_site_is_retried_with_growing_waits():
    calls = []

    def handler(request):
        calls.append(request.url.path)
        return httpx.Response(503 if len(calls) < 3 else 200, text=LONG)

    [brief], waits = run(handler, {"acme": "https://a.test"}, paths=("/",))
    assert brief.status == "ok" and brief.retries == 2 and waits == [1.0, 2.0]


def test_forbidden_site_is_not_retried():
    [brief], waits = run(lambda r: httpx.Response(403), {"acme": "https://a.test"})
    assert brief.status == "skipped" and waits == []


def test_one_dead_site_does_not_stop_the_others():
    def handler(request):
        if request.url.host == "dead.test":
            raise httpx.ConnectError("refused")
        return httpx.Response(200, text=LONG)

    briefs, _ = run(handler, {"dead": "https://dead.test", "acme": "https://a.test"})
    assert [b.status for b in briefs] == ["skipped", "ok"]
    assert "ConnectError" in briefs[0].error


def test_missing_about_page_is_fine():
    def handler(request):
        return httpx.Response(404 if request.url.path == "/about" else 200, text=LONG)

    [brief], _ = run(handler, {"acme": "https://a.test"})
    assert brief.status == "ok" and len(brief.facts) == 1


def test_empty_site_is_rendered_in_the_browser():
    [brief], _ = run(
        lambda r: httpx.Response(200, text="<div id='app'></div>"), {"a": "https://a.test"}
    )
    assert brief.rendered_pages == ["/", "/about"] and brief.status == "ok"


def test_a_failing_model_skips_only_that_company():
    class Broken(OneFact):
        async def extract(self, company, pages):
            if company == "bad":
                raise ValueError("not JSON")
            return await super().extract(company, pages)

    companies = {"bad": "https://b.test", "acme": "https://a.test"}
    briefs, _ = run(lambda r: httpx.Response(200, text=LONG), companies, model=Broken())
    assert [b.status for b in briefs] == ["skipped", "ok"]


def test_cost_uses_the_configured_prices():
    ok = lambda r: httpx.Response(200, text=LONG)  # noqa: E731
    [brief], _ = run(ok, {"a": "https://a.test"}, usd_per_million_in=2, usd_per_million_out=10)
    assert brief.cost_usd == pytest.approx(0.003)


def test_never_more_companies_at_once_than_workers():
    active = peak = 0

    class Slow(OneFact):
        async def extract(self, company, pages):
            nonlocal active, peak
            active += 1
            peak = max(peak, active)
            await asyncio.sleep(0.01)
            active -= 1
            return await super().extract(company, pages)

    companies = {str(n): f"https://s{n}.test" for n in range(8)}
    run(lambda r: httpx.Response(200, text=LONG), companies, model=Slow(), workers=3)
    assert peak == 3
