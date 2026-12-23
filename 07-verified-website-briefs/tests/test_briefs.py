import asyncio
from collections.abc import Callable
from typing import Any

import httpx
import pytest
from pydantic import HttpUrl

from briefs import (
    Brief,
    DroppedFact,
    Fact,
    Match,
    Model,
    ModelBusyError,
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


def test_page_text_drops_menus_banners_footers_and_scripts() -> None:
    html = (
        "<nav><p>Menu</p></nav><div id='cookie-banner'><p>We use cookies</p></div>"
        "<div class='newsletter box'><p>Sign up</p></div><script>var x = 'code'</script>"
        "<main><h1>Acme</h1><p>Blue  <b>steel</b>\n shelves.</p></main><footer><p>2026</p></footer>"
    )
    assert page_text(html) == "Acme\nBlue steel shelves."


@pytest.mark.parametrize(
    ("html", "text"),
    [
        ("<ul><li><p>One line</p></li><li>Two</li></ul>", "One line\nTwo"),
        ("<ul><li>Outer<ul><li>Inner</li></ul></li></ul>", "Outer\nInner"),
        ("<div>Plain <b>div</b>\n text</div><div>More</div>", "Plain div text\nMore"),
        ("<form><p>Page in a form</p><input value='x'></form>", "Page in a form"),
        ("<div class='no-cookie-consent'><p>Real text</p></div>", "Real text"),
        ("<div id='onetrust-banner-sdk'>Cookies!</div><p>Real text</p>", "Real text"),
        ("<!-- <p>Trusted by 500 hospitals.</p> --><p>Real text</p>", "Real text"),
        ("<p style='display:none'>Old</p><p hidden>Old</p><p>Real text</p>", "Real text"),
        ("<p><span>Steel shelves</span>\n<span>for shops.</span></p>", "Steel shelves for shops."),
        ("<header><ul><li>Menu</li></ul><h1>Hero</h1></header><p>Text</p>", "Hero\nText"),
    ],
)
def test_real_world_markup(html: str, text: str) -> None:
    assert page_text(html) == text


def test_needs_browser_looks_at_readable_text_not_html_size() -> None:
    app = "<div id='app'></div><script>" + "x" * 50_000 + "</script>"
    banner = "<div class='cookie-consent'><p>" + "We value your privacy. " * 40 + "</p></div>"
    assert needs_browser(app)
    assert needs_browser(app + banner)
    assert needs_browser("<!-- " + "Notes for developers. " * 40 + "-->" + app)
    assert needs_browser("<div>" + "Please enable JavaScript to use this site. " * 8 + "</div>")
    assert not needs_browser(LONG)


def supported(quote: str, text: str) -> tuple[str, Match]:
    support = find_support(quote, text)
    assert support is not None
    return support


def test_exact_quote_ignores_case_spacing_and_quote_marks() -> None:
    sentence, match = supported("we supply  85 offices", TEXT)
    assert (sentence, match) == ("We supply 85 offices in Hamburg.", "exact")


def test_paraphrase_is_replaced_by_the_real_sentence() -> None:
    sentence, match = supported("Company is hiring two pattern cutters, new Porto studio", TEXT)
    assert sentence == "We are hiring two pattern cutters for our new studio in Porto."
    assert match == "repaired"


def test_paraphrase_skips_a_similar_sentence_with_another_number() -> None:
    page = "We supply 850 offices in Hamburg. We supply 85 offices in Hamburg."
    sentence, _ = supported("Company supplies 85 offices in Hamburg", page)
    assert sentence == "We supply 85 offices in Hamburg."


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
def test_unsupported_quotes_find_nothing(quote: str) -> None:
    assert find_support(quote, TEXT) is None


@pytest.mark.parametrize(
    ("quote", "page"),
    [
        ("ship outside the European Union", "We don't ship outside the European Union."),
        ("ship outside the European Union", "We don’t ship outside the European Union."),
        ("We ship outside the EU", "We rarely ship outside the EU."),
        ("We ship to every country", "We ship to every country except France."),
        ("We offer engraving on all mugs", "We stopped offering engraving on all mugs."),
        ("Nike acquired our company in Berlin", "Our company in Berlin acquired Nike."),
        ("We sell to hotels but not to restaurants", "We sell to restaurants but not to hotels."),
        ("We run ten stores in Ghent", "We run two stores in Ghent."),
        ("We supplied five billion offices", "We supplied five million offices."),
        ("Revenue reached $5 million in May", "Revenue reached $5 billion in May."),
        ("Revenue reached $5 million in May", "Revenue reached €5 million in May."),
        ("We work with 50% of shops in Ghent", "We work with 50 shops in Ghent."),
        ("We make men's running shoes", "We make women's running shoes."),
    ],
)
def test_sentences_that_look_similar_but_say_something_else(quote: str, page: str) -> None:
    assert find_support(quote, page) is None


@pytest.mark.parametrize(
    ("quote", "page"),
    [
        (
            "We sell mugs. We ship them to 40 countries.",
            "We sell mugs. We ship them to 40 countries.",
        ),
        ("Used by 10k shops across Europe", "Used by 10,000 shops across Europe."),
        ("Mugs can't be returned after use", "Mugs cannot be returned after use."),
        ("Our shop is on St. Mary Street", "Our shop is on St. Mary Street in Cardiff."),
        ("We now run 3 stores in Ghent", "We now run three stores in Ghent."),
    ],
)
def test_true_quotes_survive_small_differences(quote: str, page: str) -> None:
    assert supported(quote, page)[0] == page


def proposed(claim: str, quote: str, page: str = "/") -> ProposedFact:
    return ProposedFact(category="sells", claim=claim, quote=quote, page=page)


PAGES = [Page(path="/", url=HttpUrl("https://example.com/"), text=TEXT, rendered=False)]


def test_kept_fact_carries_the_sentence_and_url() -> None:
    fact = check_fact(proposed("Supplies 85 offices", "We supply 85 offices"), PAGES)
    assert isinstance(fact, Fact)
    assert fact.sentence == "We supply 85 offices in Hamburg."
    assert str(fact.url) == "https://example.com/"


def test_claim_with_a_number_missing_from_its_sentence_is_dropped() -> None:
    fact = check_fact(proposed("Supplies 100 offices", "We supply 85 offices in Hamburg."), PAGES)
    assert isinstance(fact, DroppedFact)
    assert "number" in fact.reason


@pytest.mark.parametrize(
    "claim", ["Market leader in luxury furniture", "Does not supply 85 offices"]
)
def test_claim_must_match_its_own_sentence(claim: str) -> None:
    assert isinstance(check_fact(proposed(claim, "We supply 85 offices"), PAGES), DroppedFact)


def test_spelled_out_scale_in_a_claim_is_compared() -> None:
    quote = "We supply five million offices."
    pages = [Page(path="/", url=HttpUrl("https://example.com/"), text=quote, rendered=False)]
    assert isinstance(check_fact(proposed("Supplies 5 million offices", quote), pages), Fact)
    wrong = check_fact(proposed("Supplies five billion offices", quote), pages)
    assert not isinstance(wrong, Fact)


def test_page_can_be_cited_by_its_full_url() -> None:
    fact = proposed("Supplies 85 offices", "We supply 85 offices", "https://example.com/")
    assert isinstance(check_fact(fact, PAGES), Fact)


def test_page_that_was_not_read_is_dropped() -> None:
    fact = check_fact(proposed("x", "We supply 85 offices", "/press"), PAGES)
    assert isinstance(fact, DroppedFact)


class OneFact:
    async def extract(self, company: str, pages: list[Page]) -> ModelReply:
        quote = "Acme makes blue steel shelves for small workshops in Ghent."
        fact = ProposedFact(category="sells", claim="Steel shelves", quote=quote, page="/")
        return ModelReply(facts=[fact.model_dump()], tokens_in=1000, tokens_out=100)


def run(
    handler: Callable[[httpx.Request], httpx.Response],
    companies: dict[str, str],
    model: Model | None = None,
    **options: Any,
) -> tuple[list[Brief], list[float]]:
    waits: list[float] = []

    async def sleep(seconds: float) -> None:
        waits.append(seconds)

    async def render(url: str) -> str:
        return LONG

    async def go() -> list[Brief]:
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            runner = Runner(client, model or OneFact(), render, sleep=sleep, **options)
            return await runner.run(companies)

    return asyncio.run(go()), waits


def test_busy_site_is_retried_with_growing_waits() -> None:
    calls = []

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path != "/":
            return httpx.Response(404)
        calls.append(request.headers["user-agent"])
        return httpx.Response(503 if len(calls) < 3 else 200, text=LONG)

    [brief], waits = run(handler, {"acme": "https://a.test"})
    assert brief.status == "ok" and brief.retries == 2 and waits == [1.0, 2.0]
    assert set(calls) == {"verified-briefs-demo"}


def test_forbidden_site_is_not_retried() -> None:
    [brief], waits = run(lambda r: httpx.Response(403), {"acme": "https://a.test"})
    assert brief.status == "skipped" and waits == []


def test_one_dead_site_does_not_stop_the_others() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.host == "dead.test":
            raise httpx.ConnectError("refused")
        return httpx.Response(200, text=LONG)

    briefs, _ = run(handler, {"dead": "https://dead.test", "acme": "https://a.test"})
    assert [b.status for b in briefs] == ["skipped", "ok"]
    assert "ConnectError" in briefs[0].failed_pages["/"]


@pytest.mark.parametrize("status", [403, 404, 410, 500])
def test_a_bad_about_page_does_not_lose_the_homepage(status: int) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200 if request.url.path == "/" else status, text=LONG)

    [brief], _ = run(handler, {"acme": "https://a.test"})
    assert brief.status == "ok" and len(brief.facts) == 1
    assert ("/about" in brief.failed_pages) == (status != 404)


def test_second_about_address_is_tried() -> None:
    seen = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request.url.path)
        return httpx.Response(404 if request.url.path == "/about" else 200, text=LONG)

    run(handler, {"acme": "https://a.test"})
    assert seen[-2:] == ["/about", "/about-us"]


def test_redirects_are_followed_and_the_final_address_is_shown() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.host == "a.test":
            return httpx.Response(
                301, headers={"location": f"https://www.a.test{request.url.path}"}
            )
        return httpx.Response(200, text=LONG)

    [brief], _ = run(handler, {"acme": "a.test"})  # a bare domain works too
    assert str(brief.facts[0].url) == "https://www.a.test/"


def test_robots_txt_is_respected() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/robots.txt":
            return httpx.Response(200, text="User-agent: *\nDisallow: /")
        raise AssertionError("page must not be requested")

    [brief], _ = run(handler, {"acme": "https://a.test"})
    assert brief.status == "skipped" and "robots.txt" in brief.failed_pages["/"]


def test_robots_txt_is_found_behind_a_redirect() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.host == "a.test":
            return httpx.Response(
                301, headers={"location": f"https://www.a.test{request.url.path}"}
            )
        if request.url.path == "/robots.txt":
            return httpx.Response(200, text="User-agent: *\nDisallow: /")
        return httpx.Response(200, text=LONG)

    [brief], _ = run(handler, {"acme": "https://a.test"})
    assert brief.status == "skipped" and "robots.txt" in brief.failed_pages["/"]


def test_robots_txt_is_checked_before_a_redirect_is_followed() -> None:
    seen = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request.url.path)
        if request.url.path == "/robots.txt":
            return httpx.Response(200, text="User-agent: *\nDisallow: /private")
        return httpx.Response(302, headers={"location": "/private"})

    [brief], _ = run(handler, {"acme": "https://acme.test"})
    assert brief.status == "skipped" and "robots.txt" in brief.failed_pages["/"]
    assert "/private" not in seen


def test_endless_redirects_are_given_up() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/robots.txt":
            return httpx.Response(404)
        return httpx.Response(302, headers={"location": "/"})

    [brief], _ = run(handler, {"acme": "https://acme.test"})
    assert "TooManyRedirects" in brief.failed_pages["/"]


def test_busy_model_is_retried_and_malformed_facts_are_dropped() -> None:
    class Flaky(OneFact):
        calls = 0

        async def extract(self, company: str, pages: list[Page]) -> ModelReply:
            self.calls += 1
            if self.calls == 1:
                raise ModelBusyError("rate limit")
            reply = await super().extract(company, pages)
            reply.facts.append({"claim": "no quote"})
            return reply

    ok = httpx.Response
    [brief], waits = run(lambda r: ok(200, text=LONG), {"a": "https://a.test"}, model=Flaky())
    assert waits == [1.0] and len(brief.facts) == 1 and brief.tokens_in == 1000
    assert [d.reason for d in brief.dropped] == ["malformed fact"]


def test_empty_site_is_rendered_in_the_browser() -> None:
    [brief], _ = run(
        lambda r: httpx.Response(200, text="<div id='app'></div>"), {"a": "https://a.test"}
    )
    assert brief.rendered_pages == ["/", "/about"] and brief.status == "ok"


def test_a_failing_model_skips_only_that_company() -> None:
    class Broken(OneFact):
        async def extract(self, company: str, pages: list[Page]) -> ModelReply:
            if company == "bad":
                raise ValueError("not JSON")
            return await super().extract(company, pages)

    companies = {"bad": "https://b.test", "acme": "https://a.test"}
    briefs, _ = run(lambda r: httpx.Response(200, text=LONG), companies, model=Broken())
    assert [b.status for b in briefs] == ["skipped", "ok"]


def test_cost_uses_the_configured_prices() -> None:
    ok = lambda r: httpx.Response(200, text=LONG)  # noqa: E731
    [brief], _ = run(ok, {"a": "https://a.test"}, usd_per_million_in=2, usd_per_million_out=10)
    assert brief.cost_usd == pytest.approx(0.003)


def test_never_more_companies_at_once_than_workers() -> None:
    active = peak = 0

    class Slow(OneFact):
        async def extract(self, company: str, pages: list[Page]) -> ModelReply:
            nonlocal active, peak
            active += 1
            peak = max(peak, active)
            await asyncio.sleep(0.01)
            active -= 1
            return await super().extract(company, pages)

    companies = {str(n): f"https://s{n}.test" for n in range(8)}
    run(lambda r: httpx.Response(200, text=LONG), companies, model=Slow(), workers=3)
    assert peak == 3
