"""Turn company websites into short briefs in which every fact is backed by a real sentence.

The language model only proposes facts. Code decides which ones survive: a fact is kept
only if a sentence that is really on the page supports it, and the brief always shows the
page's own sentence, never the model's wording of it.
"""

from __future__ import annotations

import asyncio
import re
import unicodedata
from collections.abc import Awaitable, Callable
from difflib import SequenceMatcher
from typing import Literal, Protocol, TypeVar

import httpx
from bs4 import BeautifulSoup
from pydantic import BaseModel, HttpUrl

MIN_TEXT_CHARS = 200
MATCH_THRESHOLD = 0.72
RETRY_STATUS = {429, 500, 502, 503, 504}

Category = Literal["sells", "customers", "notable"]
Match = Literal["exact", "repaired"]
T = TypeVar("T")


class ProposedFact(BaseModel):
    """What the model returns. Nothing in here is trusted yet."""

    category: Category
    claim: str
    quote: str
    page: str


class Fact(BaseModel):
    category: Category
    claim: str
    sentence: str
    url: HttpUrl
    match: Match


class DroppedFact(BaseModel):
    claim: str
    quote: str
    reason: str


class Page(BaseModel):
    path: str
    url: HttpUrl
    text: str
    rendered: bool


class Brief(BaseModel):
    company: str
    status: Literal["ok", "skipped"]
    facts: list[Fact] = []
    dropped: list[DroppedFact] = []
    rendered_pages: list[str] = []
    retries: int = 0
    tokens_in: int = 0
    tokens_out: int = 0
    cost_usd: float = 0.0
    error: str | None = None


class ModelReply(BaseModel):
    facts: list[ProposedFact]
    tokens_in: int
    tokens_out: int


class Model(Protocol):
    """One small adapter per provider implements this. The rest of the code never changes."""

    async def extract(self, company: str, pages: list[Page]) -> ModelReply: ...


# --- Page text -----------------------------------------------------------------------

NOISE_TAGS = ["script", "style", "noscript", "template", "svg", "nav", "footer", "aside", "form"]
NOISE_NAME = re.compile(r"cookie|consent|gdpr|navbar|breadcrumb|newsletter|site-?footer", re.I)
BLOCK_TAGS = ["h1", "h2", "h3", "h4", "p", "li", "td", "blockquote", "figcaption", "dd", "dt"]


def page_text(html: str) -> str:
    """Readable text of a page, one block per line, without menus, banners and footers."""
    soup = BeautifulSoup(html, "html.parser")
    for tag in soup(NOISE_TAGS):
        tag.decompose()
    for tag in soup.find_all(attrs={"role": ["navigation", "contentinfo", "dialog"]}):
        tag.decompose()
    for tag in soup.find_all(True):
        if tag.decomposed or tag.name in ("html", "body", "main"):
            continue
        names = " ".join([tag.get("id") or "", *(tag.get("class") or [])])
        if NOISE_NAME.search(names):
            tag.decompose()
    blocks = [
        " ".join(tag.get_text(" ", strip=True).split())
        for tag in soup.find_all(BLOCK_TAGS)
        if not tag.find(BLOCK_TAGS)
    ]
    return "\n".join(block for block in blocks if block)


def needs_browser(html: str) -> bool:
    """True if the plain download has too little readable text to describe a company.

    The decision uses the cleaned text, not the size of the HTML: a JavaScript app ships
    a lot of code and an empty body, and a cookie banner alone must not count as content.
    """
    return len(page_text(html)) < MIN_TEXT_CHARS


# --- Checking a fact against the page --------------------------------------------------

NEGATIONS = {"no", "not", "never", "without", "none", "cannot"}
STOPWORDS = {"a", "an", "and", "are", "at", "by", "for", "from", "in", "is", "it", "its", "of"}
STOPWORDS |= {"on", "or", "our", "the", "their", "they", "to", "we", "with", "you", "your"}


def normalise(text: str) -> str:
    text = unicodedata.normalize("NFKC", text).translate(str.maketrans("‘’“”–—", "''\"\"--"))
    return " ".join(text.casefold().split()).strip(" .\"'")


def sentences(text: str) -> list[str]:
    return [
        part.strip()
        for line in text.splitlines()
        for part in re.split(r"(?<=[.!?])\s+(?=[A-Z0-9\"“])", line)
        if part.strip()
    ]


def numbers(text: str) -> set[str]:
    return {n.replace(",", "") for n in re.findall(r"\d+(?:[.,]\d+)*", text)}


def words(text: str) -> list[str]:
    return re.findall(r"[^\W\d_]+(?:n't)?", normalise(text))


def negated(text: str) -> bool:
    return any(word in NEGATIONS or word.endswith("n't") for word in words(text))


def similarity(quote: str, sentence: str) -> float:
    """Share of the quote's content words found in the sentence, small endings ignored."""
    wanted = [w for w in words(quote) if w not in STOPWORDS]
    present = [w for w in words(sentence) if w not in STOPWORDS]
    if not wanted:
        return 0.0
    hits = sum(any(SequenceMatcher(None, w, p).ratio() >= 0.8 for p in present) for w in wanted)
    return hits / len(wanted)


def find_support(quote: str, text: str) -> tuple[str, Match] | None:
    """The page's own sentence behind a quote, or None.

    A paraphrase is replaced by the closest real sentence, but only if that sentence has
    every number in the quote. Quote and sentence must always agree on negation, so
    "ship outside the EU" is not accepted from "We do not ship outside the EU".
    """
    wanted = normalise(quote)
    candidates = sentences(text)
    if len(wanted) >= 12:
        for sentence in candidates:
            if wanted in normalise(sentence) and negated(quote) == negated(sentence):
                return sentence, "exact"
    best = max(candidates, key=lambda s: similarity(quote, s), default=None)
    if best is None or similarity(quote, best) < MATCH_THRESHOLD:
        return None
    if not numbers(quote) <= numbers(best) or negated(quote) != negated(best):
        return None
    return best, "repaired"


def check_fact(proposed: ProposedFact, pages: dict[str, Page]) -> Fact | DroppedFact:
    def drop(reason: str) -> DroppedFact:
        return DroppedFact(claim=proposed.claim, quote=proposed.quote, reason=reason)

    page = pages.get(proposed.page)
    if page is None:
        return drop("the cited page was not read")
    support = find_support(proposed.quote, page.text)
    if support is None:
        return drop("no sentence on the page supports the quote")
    sentence, match = support
    if not numbers(proposed.claim) <= numbers(sentence):
        return drop("the claim has a number that its sentence does not have")
    return Fact(
        category=proposed.category,
        claim=proposed.claim,
        sentence=sentence,
        url=page.url,
        match=match,
    )


# --- Running many companies --------------------------------------------------------------

Render = Callable[[str], Awaitable[str]]


class Runner:
    def __init__(
        self,
        client: httpx.AsyncClient,
        model: Model,
        render: Render,
        *,
        paths: tuple[str, ...] = ("/", "/about"),
        workers: int = 4,
        attempts: int = 3,
        backoff: float = 1.0,
        usd_per_million_in: float = 0.0,
        usd_per_million_out: float = 0.0,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ) -> None:
        self.client, self.model, self.render = client, model, render
        self.paths, self.attempts, self.backoff, self.sleep = paths, attempts, backoff, sleep
        self.price_in, self.price_out = usd_per_million_in, usd_per_million_out
        self.slots = asyncio.Semaphore(workers)

    async def retry(self, brief: Brief, call: Callable[[], Awaitable[T]]) -> T:
        for attempt in range(1, self.attempts + 1):
            try:
                return await call()
            except (httpx.TransportError, httpx.HTTPStatusError) as error:
                status = getattr(getattr(error, "response", None), "status_code", None)
                if attempt == self.attempts or (status and status not in RETRY_STATUS):
                    raise
                brief.retries += 1
                await self.sleep(self.backoff * 2 ** (attempt - 1))
        raise AssertionError("unreachable")

    async def read_page(self, brief: Brief, base: str, path: str) -> Page | None:
        url = base.rstrip("/") + path

        async def download() -> httpx.Response:
            response = await self.client.get(url)
            if response.status_code != 404:
                response.raise_for_status()
            return response

        response = await self.retry(brief, download)
        if response.status_code == 404:
            return None
        html, rendered = response.text, False
        if needs_browser(html):
            html, rendered = await self.render(url), True
            brief.rendered_pages.append(path)
        return Page(path=path, url=url, text=page_text(html), rendered=rendered)

    async def company(self, name: str, base: str) -> Brief:
        brief = Brief(company=name, status="ok")
        async with self.slots:
            try:
                found = [await self.read_page(brief, base, path) for path in self.paths]
                pages = [page for page in found if page and page.text]
                if not pages:
                    raise ValueError("no readable text on the site")
                reply = await self.retry(brief, lambda: self.model.extract(name, pages))
            except Exception as error:  # one bad site must never stop the other companies
                brief.status, brief.error = "skipped", f"{type(error).__name__}: {error}"
                return brief
        by_path = {page.path: page for page in pages}
        for proposed in reply.facts:
            result = check_fact(proposed, by_path)
            (brief.facts if isinstance(result, Fact) else brief.dropped).append(result)
        brief.tokens_in, brief.tokens_out = reply.tokens_in, reply.tokens_out
        brief.cost_usd = round(
            (reply.tokens_in * self.price_in + reply.tokens_out * self.price_out) / 1_000_000, 6
        )
        return brief

    async def run(self, companies: dict[str, str]) -> list[Brief]:
        return list(await asyncio.gather(*(self.company(n, u) for n, u in companies.items())))
