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
from typing import Any, Literal, Protocol, TypeVar
from urllib.parse import urlsplit
from urllib.robotparser import RobotFileParser

import httpx
from bs4 import BeautifulSoup, Comment
from pydantic import BaseModel, HttpUrl, ValidationError

USER_AGENT = "verified-briefs-demo"
MIN_TEXT_CHARS = 200
QUOTE_MATCH = 0.85  # share of the quote's content words that the sentence must contain
ORDER_MATCH = 0.8  # share of those words that must also come in the same order
CLAIM_MATCH = 0.5  # share of the claim's content words that the sentence must contain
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
    failed_pages: dict[str, str] = {}
    retries: int = 0
    tokens_in: int = 0
    tokens_out: int = 0
    cost_usd: float = 0.0
    error: str | None = None


class ModelReply(BaseModel):
    """Raw facts and token counts. A malformed fact is dropped later, not the whole reply."""

    facts: list[Any]
    tokens_in: int
    tokens_out: int


class ModelBusyError(Exception):
    """An adapter raises this for rate limits and outages, so the call is retried."""


class Model(Protocol):
    """One small adapter per provider implements this. The rest of the code never changes."""

    async def extract(self, company: str, pages: list[Page]) -> ModelReply: ...


# --- Page text -----------------------------------------------------------------------

NOISE_TAGS = ["script", "style", "noscript", "template", "svg", "nav", "footer", "aside"]
NOISE_TAGS += ["button", "select", "option", "input", "textarea"]
NOISE_ROLES = ["navigation", "contentinfo", "dialog", "alertdialog"]
BLOCK_BREAK = "\x1e"
HIDDEN = "[hidden], [aria-hidden=true], [style*='display:none' i], [style*='display: none' i]"
NOISE_NAME = re.compile(
    r"cookie|consent|gdpr|onetrust|didomi|usercentrics|navbar|breadcrumb|newsletter|site-?footer",
    re.I,
)
BLOCK_TAGS = ["address", "article", "blockquote", "br", "dd", "div", "dl", "dt", "figcaption"]
BLOCK_TAGS += ["h1", "h2", "h3", "h4", "h5", "h6", "header", "li", "main", "ol", "p", "section"]
BLOCK_TAGS += ["table", "td", "th", "tr", "ul"]
JAVASCRIPT_NOTICE = re.compile(r"(enable|requires?|turn on|activate) javascript", re.I)


def page_text(html: str) -> str:
    """Readable text of a page, one block per line, without menus, banners and footers."""
    soup = BeautifulSoup(html, "html.parser")
    for comment in soup.find_all(string=lambda node: isinstance(node, Comment)):
        comment.extract()
    for tag in soup(NOISE_TAGS) + soup.select("header ul, header ol"):
        tag.decompose()
    for tag in soup.find_all(role=NOISE_ROLES) + soup.select(HIDDEN):
        tag.decompose()
    total = len(soup.get_text())
    for tag in soup.find_all(True):
        if tag.decomposed or tag.name in ("html", "body", "main"):
            continue
        names = " ".join([str(tag.get("id") or ""), *(tag.get("class") or [])])
        # A page wrapper can carry such a name too, so a hit must be a small part of the page
        # or start with the words of a banner.
        if NOISE_NAME.search(names):
            text = tag.get_text(" ", strip=True)
            if len(text) < total / 2 or re.search(r"cookie|privacy", text[:200], re.I):
                tag.decompose()
    for tag in soup.find_all(BLOCK_TAGS):
        tag.insert_before(BLOCK_BREAK)
        tag.insert_after(BLOCK_BREAK)
    body = soup.body or soup
    # Line breaks in the source are only spaces; the added breaks separate blocks.
    text = "".join(body.find_all(string=True))
    return "\n".join(line for raw in text.split(BLOCK_BREAK) if (line := " ".join(raw.split())))


def needs_browser(html: str) -> bool:
    """True if the plain download has too little readable text to describe a company.

    The decision uses the cleaned text, not the size of the HTML: a JavaScript app ships
    a lot of code and an empty body, and a cookie banner alone must not count as content.
    """
    text = page_text(html)
    return len(text) < MIN_TEXT_CHARS or (
        len(text) < 4 * MIN_TEXT_CHARS and bool(JAVASCRIPT_NOTICE.search(text))
    )


# --- Checking a fact against the page --------------------------------------------------

NEGATIONS = {"no", "not", "never", "without", "none", "cannot", "nor", "neither"}
# Words that turn or limit a statement. A quote may neither lose nor gain one of them.
LIMITS = {"except", "excluding", "rarely", "hardly", "seldom", "unless", "until", "former"}
LIMITS |= {"formerly", "stopped", "discontinued", "planned", "soon", "previously"}
STOPWORDS = {"a", "an", "and", "are", "as", "at", "be", "but", "by", "can", "company", "for"}
STOPWORDS |= {"from", "has", "have", "in", "is", "it", "its", "of", "on", "or", "our", "the"}
STOPWORDS |= {"their", "they", "this", "to", "us", "we", "who", "with", "you", "your"}
NUMBER_WORDS = "one two three four five six seven eight nine ten eleven twelve".split()
SCALES = {"k": 10**3, "thousand": 10**3, "m": 10**6, "million": 10**6}
SCALES |= {"bn": 10**9, "billion": 10**9}
CURRENCY = {"$": "$", "usd": "$", "€": "€", "eur": "€", "£": "£", "gbp": "£"}
MONEY = re.compile(r"(\$|€|£|\b(?:usd|eur|gbp)\b)")
NUMBER = re.compile(r"(\d+(?:[.,]\d+)*)\s*(%|percent\b|(?:k|thousand|m|million|bn|billion)\b)?")
ABBREVIATION = re.compile(r"\b(?:St|Dr|Mr|Mrs|Ms|Inc|Ltd|Co|Corp|No|vs|approx|[A-Z])\.$")


def normalise(text: str) -> str:
    text = unicodedata.normalize("NFKC", text).translate(str.maketrans("‘’“”–—", "''\"\"--"))
    return " ".join(text.casefold().split()).strip(" .\"'")


def sentences(line: str) -> list[str]:
    parts: list[str] = []
    for part in re.split(r"(?<=[.!?])\s+(?=[A-Z0-9\"“])", line):
        if parts and ABBREVIATION.search(parts[-1]):
            parts[-1] += " " + part
        elif part.strip():
            parts.append(part.strip())
    return parts


def with_digits(text: str) -> str:
    """Normalised text with "five million" written as "5 million"."""
    text = normalise(text)
    for n, word in enumerate(NUMBER_WORDS, 1):
        text = re.sub(rf"\b{word}\b", str(n), text)
    return text


def numbers(text: str) -> set[str]:
    """Every number with scale, percent sign and currencies: 5 million is not 5 billion."""
    text = with_digits(text)
    found = set()
    for digits, unit in NUMBER.findall(text):
        plain = re.sub(r",(?=\d{3}(?!\d))", "", digits).replace(",", ".")
        if plain.count(".") > 1:  # a date or version number, compared as written
            found.add(plain)
        elif unit in ("%", "percent"):
            found.add(f"{float(plain):.12g}%")
        else:
            found.add(f"{float(plain) * SCALES.get(unit, 1):.12g}")
    return found | {CURRENCY[sign] for sign in MONEY.findall(text)}


def stem(word: str) -> str:
    word = word.removesuffix("'s")
    if word.endswith("ies") and len(word) > 4:
        return word[:-3] + "y"
    for ending in ("ing", "ed", "es", "s", "e"):
        if word.endswith(ending) and len(word) - len(ending) >= 3:
            return word[: -len(ending)]
    return word


def words(text: str) -> list[str]:
    """Words without numbers, which numbers() compares separately."""
    return re.findall(r"[^\W\d_]+(?:'[^\W\d_]+)?", NUMBER.sub(" ", with_digits(text)))


def content(text: str) -> list[str]:
    """Content words as stems, with every kind of negation written the same way."""
    result = []
    for word in words(text):
        if word in NEGATIONS or word.endswith("n't"):
            result.append("not")
        elif word not in STOPWORDS:
            result.append(stem(word))
    return result


def limits(text: str) -> set[str]:
    return {w for w in words(text) if w in LIMITS} | ({"not"} & set(content(text)))


def overlap(part: str, sentence: str) -> float:
    wanted, present = content(part), set(content(sentence))
    return sum(word in present for word in wanted) / len(wanted) if wanted else 0.0


def in_order(quote: str, sentence: str) -> bool:
    """Most words must come in the same order: "Nike bought Acme" is not "Acme bought Nike"."""
    present = content(sentence)
    wanted = [word for word in content(quote) if word in present]
    row = [0] * (len(present) + 1)
    for word in wanted:
        previous = row[:]
        for i, other in enumerate(present, 1):
            row[i] = previous[i - 1] + 1 if word == other else max(previous[i], row[i - 1])
    return row[-1] >= ORDER_MATCH * len(wanted)


def find_support(quote: str, text: str) -> tuple[str, Match] | None:
    """The page's own sentence behind a quote, or None.

    An exact quote may span up to three neighbouring sentences. A paraphrase is replaced by
    the closest real sentence, but only if that sentence has the quote's numbers and most of
    its words in the same order. In both cases negations and limits must be the same, so
    "ship outside the EU" is not accepted from "We don't ship outside the EU".
    """
    lines = [sentences(line) for line in text.splitlines()]
    singles = [sentence for line in lines for sentence in line]
    wanted = normalise(quote)
    if len(wanted) >= 12:
        for size in (1, 2, 3):
            for line in lines:
                for start in range(len(line) - size + 1):
                    passage = " ".join(line[start : start + size])
                    if re.search(
                        rf"(?<!\w){re.escape(wanted)}(?!\w)", normalise(passage)
                    ) and limits(quote) == limits(passage):
                        return passage, "exact"
    candidates = [
        sentence
        for sentence in singles
        if overlap(quote, sentence) >= QUOTE_MATCH
        and numbers(quote) <= numbers(sentence)
        and limits(quote) == limits(sentence)
        and in_order(quote, sentence)
    ]
    if not candidates:
        return None
    return max(candidates, key=lambda sentence: overlap(quote, sentence)), "repaired"


def check_fact(proposed: ProposedFact, pages: list[Page]) -> Fact | DroppedFact:
    def drop(reason: str) -> DroppedFact:
        return DroppedFact(claim=proposed.claim, quote=proposed.quote, reason=reason)

    page = next((p for p in pages if proposed.page in (p.path, str(p.url))), None)
    if page is None:
        return drop("the cited page was not read")
    support = find_support(proposed.quote, page.text)
    if support is None:
        return drop("no sentence on the page supports the quote")
    sentence, match = support
    if not numbers(proposed.claim) <= numbers(sentence):
        return drop("the claim has a number that its sentence does not have")
    if limits(proposed.claim) != limits(sentence):
        return drop("claim and sentence differ on a negation or limit")
    if overlap(proposed.claim, sentence) < CLAIM_MATCH:
        return drop("the claim says something its sentence does not")
    return Fact(
        category=proposed.category,
        claim=proposed.claim,
        sentence=sentence,
        url=page.url,
        match=match,
    )


# --- Running many companies --------------------------------------------------------------

Render = Callable[[str], Awaitable[str]]
Rules = dict[str, RobotFileParser]  # robots.txt by origin
MAX_REDIRECTS = 5


class Runner:
    def __init__(
        self,
        client: httpx.AsyncClient,
        model: Model,
        render: Render,
        *,
        about_paths: tuple[str, ...] = ("/about", "/about-us"),
        workers: int = 4,
        attempts: int = 3,
        backoff: float = 1.0,
        usd_per_million_in: float = 0.0,
        usd_per_million_out: float = 0.0,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ) -> None:
        self.client, self.model, self.render = client, model, render
        self.about_paths, self.sleep = about_paths, sleep
        self.attempts, self.backoff = attempts, backoff
        self.price_in, self.price_out = usd_per_million_in, usd_per_million_out
        self.slots = asyncio.Semaphore(workers)

    async def retry(self, brief: Brief, call: Callable[[], Awaitable[T]]) -> T:
        for attempt in range(1, self.attempts + 1):
            try:
                return await call()
            except (httpx.TransportError, httpx.HTTPStatusError, ModelBusyError) as error:
                status = getattr(getattr(error, "response", None), "status_code", None)
                if attempt == self.attempts or (status and status not in RETRY_STATUS):
                    raise
                brief.retries += 1
                await self.sleep(self.backoff * 2 ** (attempt - 1))
        raise AssertionError("unreachable")

    async def get(self, brief: Brief, rules: Rules, url: str) -> httpx.Response:
        """Download a page. Every redirect target is checked against its own robots.txt first."""
        for _ in range(MAX_REDIRECTS + 1):
            parts = urlsplit(url)
            origin = f"{parts.scheme}://{parts.netloc}"
            if origin not in rules:
                rules[origin] = await self.robots(origin)
            if not rules[origin].can_fetch(USER_AGENT, url):
                raise PermissionError("robots.txt does not allow this page")

            async def download(target: str = url) -> httpx.Response:
                headers = {"User-Agent": USER_AGENT}
                response = await self.client.get(target, headers=headers, follow_redirects=False)
                return response if response.has_redirect_location else response.raise_for_status()

            response = await self.retry(brief, download)
            if response.next_request is None:
                return response
            url = str(response.next_request.url)
        raise httpx.TooManyRedirects(f"more than {MAX_REDIRECTS} redirects")

    async def robots(self, origin: str) -> RobotFileParser:
        """The site's robots.txt. A missing or unreadable file allows everything."""
        rules = RobotFileParser()
        try:
            url = f"{origin}/robots.txt"
            headers = {"User-Agent": USER_AGENT}
            response = await self.client.get(url, headers=headers, follow_redirects=True)
            rules.parse(response.text.splitlines() if response.status_code == 200 else [])
        except httpx.HTTPError:
            rules.parse([])
        return rules

    async def read_page(self, brief: Brief, rules: Rules, url: str, path: str) -> Page:
        response = await self.get(brief, rules, url)
        html, rendered = response.text, False
        if needs_browser(html):
            html, rendered = await self.render(str(response.url)), True
            brief.rendered_pages.append(path)
        text = page_text(html)
        if not text:
            raise ValueError("no readable text on the page")
        return Page(path=path, url=HttpUrl(str(response.url)), text=text, rendered=rendered)

    async def read_site(self, brief: Brief, base: str) -> list[Page]:
        """Homepage and the first about page that works. One bad page does not lose the other."""
        base = (base if "://" in base else f"https://{base}").rstrip("/")
        rules: Rules = {}
        pages: list[Page] = []
        for path in ("/", *self.about_paths):
            if any(page.path != "/" for page in pages):
                break
            try:
                pages.append(await self.read_page(brief, rules, base + path, path))
            except Exception as error:
                status = getattr(getattr(error, "response", None), "status_code", None)
                if status != 404:
                    brief.failed_pages[path] = short(error)
                if path == "/" and (
                    isinstance(error, httpx.TransportError) or status in RETRY_STATUS
                ):
                    break  # the whole site is down, so more pages would only cost time
        if not pages:
            raise ValueError("no page could be read")
        return pages

    async def company(self, name: str, base: str) -> Brief:
        brief = Brief(company=name, status="ok")
        async with self.slots:
            try:
                pages = await self.read_site(brief, base)
                reply = await self.retry(brief, lambda: self.model.extract(name, pages))
            except Exception as error:  # one bad site must never stop the other companies
                brief.status, brief.error = "skipped", short(error)
                return brief
        brief.tokens_in, brief.tokens_out = reply.tokens_in, reply.tokens_out
        cost = reply.tokens_in * self.price_in + reply.tokens_out * self.price_out
        brief.cost_usd = round(cost / 1_000_000, 6)
        for raw in reply.facts:
            result: Fact | DroppedFact
            try:
                result = check_fact(ProposedFact.model_validate(raw), pages)
            except ValidationError:
                result = DroppedFact(claim=str(raw)[:200], quote="", reason="malformed fact")
            if isinstance(result, Fact):
                brief.facts.append(result)
            else:
                brief.dropped.append(result)
        return brief

    async def run(self, companies: dict[str, str]) -> list[Brief]:
        return list(await asyncio.gather(*(self.company(n, u) for n, u in companies.items())))


def short(error: Exception) -> str:
    return f"{type(error).__name__}: {error}".split(" for url")[0]
