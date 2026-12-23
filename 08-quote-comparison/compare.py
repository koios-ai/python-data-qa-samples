"""Compare supplier quotes that arrive as Excel, Word, PDF or e-mail.

A language model proposes what each quote says and cites the line it read. Code then checks
every citation against the document. What the checks cannot confirm becomes an open question
for the supplier instead of a fact.
"""

from __future__ import annotations

import email
import email.policy
import json
import re
import sys
import unicodedata
from collections.abc import Callable
from decimal import Decimal
from pathlib import Path
from typing import Any, Literal

from docx import Document
from docx.table import Table
from openpyxl import Workbook, load_workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.properties import PageSetupProperties
from pydantic import BaseModel, ValidationError
from pypdf import PdfReader

# --- Reading the documents ---------------------------------------------------------------


class Line(BaseModel):
    where: str  # for example "Quote, row 4" or "page 1, line 7"
    text: str
    heading: str = ""  # the heading above it, such as "Not included:" or "Exclusions"


def read_excel(path: Path) -> list[tuple[str, str]]:
    book = load_workbook(path, data_only=True, read_only=True)
    lines = []
    for sheet in book:
        for number, row in enumerate(sheet.iter_rows(values_only=True), 1):
            cells = [str(cell) for cell in row if cell is not None]
            lines.append((f"{sheet.title}, row {number}", " | ".join(cells)))
    book.close()
    return lines


def read_word(path: Path) -> list[tuple[str, str]]:
    lines = []
    for number, block in enumerate(Document(str(path)).iter_inner_content(), 1):
        if isinstance(block, Table):
            for row_number, row in enumerate(block.rows, 1):
                text = " | ".join(cell.text for cell in row.cells)
                lines.append((f"block {number}, table row {row_number}", text))
        else:
            style = block.style.name if block.style else ""
            kind = "heading" if (style or "").startswith(("Heading", "Title")) else "paragraph"
            lines.append((f"{kind} {number}", block.text))
    return lines


def read_pdf(path: Path) -> list[tuple[str, str]]:
    return [
        (f"page {page_number}, line {number}", text)
        for page_number, page in enumerate(PdfReader(path).pages, 1)
        for number, text in enumerate(page.extract_text().splitlines(), 1)
    ]


def read_email(path: Path) -> list[tuple[str, str]]:
    message = email.message_from_bytes(path.read_bytes(), policy=email.policy.default)
    body = message.get_body(preferencelist=("plain",))
    text = body.get_content() if body else ""
    return [(f"e-mail, line {n}", line) for n, line in enumerate(text.splitlines(), 1)]


READERS: dict[str, Callable[[Path], list[tuple[str, str]]]] = {
    ".xlsx": read_excel,
    ".docx": read_word,
    ".pdf": read_pdf,
    ".eml": read_email,
}


# A line that is only a section title, also without a colon.
SECTION = re.compile(
    r"(the |our |your |what is |what's |prices? |rates? |costs? |package |tour )*"
    r"(not included|not including|included|includes|inclusions?|(do|does) not include|excluded|excludes"
    r"|exclusions?|extras?|optional( extras| services)?)( in the price)?"
)


def normalise(text: str) -> str:
    text = unicodedata.normalize("NFKC", text).replace("\u2019", "'")
    return " ".join(text.casefold().split())


def read_document(path: Path) -> list[Line]:
    reader = READERS.get(path.suffix.lower())
    if reader is None:
        raise ValueError(f"{path.name}: unsupported file type")
    lines: list[Line] = []
    heading = ""
    for where, raw in reader(path):
        text = " ".join(raw.split())
        if not text:
            continue
        if where.startswith("heading") or text.endswith(":") or SECTION.fullmatch(normalise(text)):
            heading = text
        lines.append(Line(where=where, text=text, heading=heading))
    if not lines:
        raise ValueError(f"{path.name}: no readable text, probably a scan")
    return lines


# --- What the model may say ----------------------------------------------------------------


class Price(BaseModel):
    value: Decimal
    currency: str
    per_person: bool


class Total(Price):
    quote: str


class Count(BaseModel):
    value: int
    quote: str


class Hotel(BaseModel):
    name: str
    quote: str


class Item(BaseModel):
    item: str
    status: Literal["included", "not included"]
    price: Price | None = None
    quote: str


class Reply(BaseModel):
    supplier: str
    total: Total
    hotel: Hotel
    nights: Count
    travellers: Count
    items: list[Item]


# Gets the file name and the numbered lines, returns the raw reply. One small adapter per
# provider fits here. The demo replays saved replies, so it needs no key and no internet.
Model = Callable[[str, list[Line]], Any]


# --- Checking a reply against the document ---------------------------------------------------

# Words that make "included" doubtful. If one is present, the line needs a person.
NEGATIVE = re.compile(
    r"\b(not|no|cannot|without|excl|exclud\w*|exclusions?|except|optional|on request|extras?|only|own"
    r"|pay|paid|payable|additional\w*|supplements?|surcharges?|unless|instead)\b|n't\b"
)
PER_PERSON = re.compile(r"\b(per person|per traveller|per traveler|p\.?p\.?|each)(?!\w)")
PER_OTHER = re.compile(r"(\bper |/ ?)(?!person\b|traveller\b|traveler\b)[a-z]+|\ba (night|day)\b")
AMOUNT = re.compile(r"\d+(?:[.,' ]\d{3})*(?:[.,]\d{1,2})?(?!\d)")
CURRENCY = re.compile(
    r"\b(?:eur|euros?|usd|gbp|aud|cad|nzd|chf|inr|aed|thb|sgd|myr|idr|vnd|lkr|jpy|cny|zar)\b"
    r"|[a-z]*[€$£₹]"
)
TOTAL = ["total", "price"]
# Words that make a price with a service in it a price for the whole trip.
PACKAGE = re.compile(r"\b(totals?|incl\w*|with|packages?|groups?)\b")
SIGNS = {"EURO": "EUR", "EUROS": "EUR", "€": "EUR", "$": "USD", "US$": "USD", "£": "GBP", "₹": "INR"}


def amounts(text: str) -> set[Decimal]:
    """Every number in a line: 1.298,00 and 1,298.00 and 1298 are the same amount."""
    found = set()
    for raw in AMOUNT.findall(text):
        whole, cents = raw, ""
        if match := re.search(r"[.,](\d{1,2})$", raw):
            whole, cents = raw[: match.start()], match[1]
        found.add(Decimal(re.sub(r"\D", "", whole) + (f".{cents}" if cents else "")))
    return found


def mentions(words: list[str], text: str) -> bool:
    return any(re.search(rf"\b{re.escape(normalise(w))}\b", normalise(text)) for w in words)


def find_line(quote: str, lines: list[Line]) -> Line | None:
    wanted = normalise(quote)
    if not wanted:
        return None
    pattern = rf"(?<!\w){re.escape(wanted)}(?!\w)"
    return next((line for line in lines if re.search(pattern, normalise(line.text))), None)


def currencies(text: str) -> set[str]:
    found = {match.upper() for match in CURRENCY.findall(text)}
    return {SIGNS.get(name, name) for name in found}


def prices(text: str) -> set[Decimal]:
    """The numbers in a line that are money: next to a currency, or else alone in a table cell."""
    text = normalise(text)
    named = currencies(text)
    if named:
        money = rf"(?:{CURRENCY.pattern})"
        after = re.findall(rf"{money} ?({AMOUNT.pattern})", text)
        before = re.findall(rf"(?<![\d.,])({AMOUNT.pattern}) ?{money}", text)
        if after or before:
            return amounts(" | ".join([*after, *before]))
    cells = [cell for cell in text.split(" | ") if AMOUNT.fullmatch(cell)]
    return amounts(" | ".join(cells) if cells or named else text)


def price_problem(price: Price, line: Line, lines: list[Line]) -> str | None:
    text = normalise(line.text)
    found = prices(text)
    if price.value not in found:
        return "the amount is not in the cited line"
    if len(found) > 1:
        return "the cited line has more than one amount"
    # A spreadsheet names the currency in a column header, so fall back to the whole document.
    named = currencies(text) or currencies(normalise(" ".join(other.text for other in lines)))
    if named != {price.currency}:
        return "the currency is not clear from the document"
    if PER_OTHER.search(text) or price.per_person != bool(PER_PERSON.search(text)):
        return "per person or per group is unclear"
    return None


def total_problem(total: Total, line: Line | None, lines: list[Line], request: dict[str, Any]) -> str | None:
    if line is None:
        return "the cited line does not exist"
    if not mentions(TOTAL, line.text):
        return "the cited line is not a total"
    services = [*request["items"].values(), ["hotel", "accommodation"], ["flight", "flights"]]
    if any(mentions(words, line.text) for words in services):
        return "the cited line may cover one service only"
    # "City tax price: 32" is no second total, but "Total including breakfast: 1200" is one.
    others = [
        other
        for other in lines
        if mentions(TOTAL, other.text)
        and (PACKAGE.search(normalise(other.text)) or sum(mentions(words, other.text) for words in services) != 1)
    ]
    if any(prices(other.text) - prices(line.text) for other in others):
        return "the offer names more than one total or price"
    return price_problem(total, line, lines)


class Cell(BaseModel):
    status: Literal["included", "not included", "not mentioned", "check"]
    price: Price | None = None
    where: str = ""
    text: str = ""


class Quote(BaseModel):
    file: str
    supplier: str
    total: Price | None = None
    total_eur: Decimal | None = None  # for the whole group, as offered
    comparable_eur: Decimal | None = None  # with the requested items that cost extra
    hotel: str | None = None
    nights: int | None = None
    travellers: int | None = None
    items: dict[str, Cell] = {}
    questions: list[str] = []
    evidence: list[tuple[str, str, str]] = []  # what, where, the document's own words


def is_negative(line: Line) -> bool:
    return bool(NEGATIVE.search(normalise(f"{line.heading} {line.text}")))


def check_item(name: str, words: list[str], proposed: list[Item], lines: list[Line]) -> Cell:
    results = []
    for item in proposed:
        line = find_line(item.quote, lines)
        if line is None or not mentions(words, line.text):
            continue  # an invented citation counts as nothing at all
        cell = Cell(status=item.status, where=line.where, text=line.text)
        missing = item.status == "not included"
        # Every line that mentions the service has to agree, not only the cited one.
        same = [line, *(other for other in lines if mentions(words, other.text))]
        conflict = next((other for other in same if is_negative(other) != missing), None)
        if conflict:
            cell = Cell(status="check", where=conflict.where, text=conflict.text)
        elif missing and item.price and not price_problem(item.price, line, lines):
            cell.price = item.price  # only an extra has a price of its own
        results.append(cell)
    if results and len({cell.status for cell in results}) == 1:
        return results[0]
    if results:
        return Cell(status="check", where=results[0].where, text=results[0].text)
    # The model gave nothing usable, so look for the item in the document itself.
    line = next((line for line in lines if mentions(words, line.text)), None)
    if line:
        return Cell(status="check", where=line.where, text=line.text)
    return Cell(status="not mentioned")


def money(price: Price, travellers: int | None, request: dict[str, Any]) -> Decimal | None:
    """Amount for this many travellers in the request's currency, or None if that is unknown."""
    rate = Decimal(1)
    if price.currency != request["currency"]:
        known = request["example_rates_to_eur"].get(price.currency)
        if known is None:
            return None
        rate = Decimal(known)
    people = travellers if price.per_person else 1
    if people is None:
        return None
    return (price.value * people * rate).quantize(Decimal("0.01"))


def check_reply(file: str, raw: Any, lines: list[Line], request: dict[str, Any]) -> Quote:
    try:
        reply = Reply.model_validate(raw)
    except ValidationError:
        question = "The model's reply was unusable. Read this quote by hand."
        return Quote(file=file, supplier=Path(file).stem, questions=[question])
    named = find_line(reply.supplier, lines)
    quote = Quote(file=file, supplier=reply.supplier if named else Path(file).stem)

    line = find_line(reply.total.quote, lines)
    problem = total_problem(reply.total, line, lines, request)
    if line is None or problem:
        quote.questions.append(f"What is the total price? ({problem})")
    else:
        quote.total = Price(**reply.total.model_dump(exclude={"quote"}))
        quote.evidence.append(("Total price", line.where, line.text))

    line = find_line(reply.hotel.quote, lines)
    if line and mentions([reply.hotel.name], line.text):
        quote.hotel = reply.hotel.name
        quote.evidence.append(("Hotel", line.where, line.text))
    else:
        quote.questions.append("Which hotel is offered?")

    for field in ("nights", "travellers"):
        count: Count = getattr(reply, field)
        line = find_line(count.quote, lines)
        pattern = rf"\b{count.value} {field}\b"
        if line is None or not re.search(pattern, normalise(line.text)):
            quote.questions.append(f"How many {field} does the price cover?")
            continue
        setattr(quote, field, count.value)
        quote.evidence.append((field.capitalize(), line.where, line.text))
        if count.value != request[field]:
            quote.questions.append(
                f"The offer is for {count.value} {field}, we asked for {request[field]}. Can you requote?"
            )

    for name, words in request["items"].items():
        proposed = [item for item in reply.items if item.item == name]
        cell = check_item(name, words, proposed, lines)
        quote.items[name] = cell
        if cell.where:
            quote.evidence.append((name, cell.where, cell.text))
        if cell.status == "not mentioned":
            quote.questions.append(f"{name}: is it included? The offer does not mention it.")
        elif cell.status == "check":
            quote.questions.append(f'{name}: please confirm. The offer says "{cell.text}".')
        elif cell.status == "not included" and not cell.price:
            quote.questions.append(f"{name}: what does it cost? It is not included.")

    extras = [cell.price for cell in quote.items.values() if cell.price]
    known = {request["currency"], *request["example_rates_to_eur"]}
    used = {price.currency for price in [quote.total, *extras] if price}
    quote.questions += [f"Which exchange rate applies to {code}?" for code in sorted(used - known)]
    if quote.total:
        quote.total_eur = money(quote.total, quote.travellers, request)
    if quote.total_eur is not None and not quote.questions:
        added = [money(price, quote.travellers, request) for price in extras]
        quote.comparable_eur = quote.total_eur + sum(amount for amount in added if amount is not None)
    return quote


def compare(paths: list[Path], model: Model, request: dict[str, Any]) -> list[Quote]:
    quotes = []
    for path in paths:
        try:
            lines = read_document(path)
            raw = model(path.name, lines)
        except Exception as error:  # one unreadable quote must not stop the others
            question = f"Not read: {error}"
            quotes.append(Quote(file=path.name, supplier=path.stem, questions=[question]))
            continue
        quotes.append(check_reply(path.name, raw, lines, request))
    return quotes


# --- The workbook ------------------------------------------------------------------------------

COLOURS = {"included": "D9EAD3", "not included": "F4CCCC", "not mentioned": "FFF2CC", "check": "FFF2CC"}


def label(cell: Cell) -> str:
    if cell.price:
        per = " per person" if cell.price.per_person else ""
        return f"not included, {cell.price.currency} {cell.price.value}{per}"
    return "please confirm" if cell.status == "check" else cell.status


def write_workbook(quotes: list[Quote], request: dict[str, Any], path: Path) -> None:
    book = Workbook()
    sheet = book.worksheets[0]
    sheet.title = "Comparison"
    missing = "not confirmed"
    rows: list[list[Any]] = [
        [request["trip"], *(quote.supplier for quote in quotes)],
        [
            "Price as offered",
            *(
                f"{q.total.currency} {q.total.value}" + (" per person" if q.total.per_person else "")
                if q.total
                else missing
                for q in quotes
            ),
        ],
        ["Group price in EUR, as offered", *(q.total_eur or missing for q in quotes)],
        ["Group price in EUR for everything requested", *(q.comparable_eur or "open questions" for q in quotes)],
        ["Hotel", *(q.hotel or missing for q in quotes)],
        [f"Nights (requested: {request['nights']})", *(q.nights or missing for q in quotes)],
        [f"Travellers (requested: {request['travellers']})", *(q.travellers or missing for q in quotes)],
    ]
    for name in request["items"]:
        rows.append([name, *(label(q.items[name]) if name in q.items else "" for q in quotes)])
    rows.append(["Open questions", *(len(quote.questions) for quote in quotes)])
    fill(sheet, rows)
    for row in sheet.iter_rows(min_row=3, max_row=4, min_col=2):
        for cell in row:
            cell.number_format = "#,##0.00"
    for column, quote in enumerate(quotes, 2):
        for number, name in enumerate(request["items"], 8):
            if name in quote.items:
                colour = COLOURS[quote.items[name].status]
                sheet.cell(number, column).fill = PatternFill("solid", fgColor=colour)
    questions = [[quote.supplier, question] for quote in quotes for question in quote.questions]
    fill(book.create_sheet("Questions"), [["Supplier", "Question"], *questions])
    evidence = [[quote.supplier, quote.file, *entry] for quote in quotes for entry in quote.evidence]
    header = ["Supplier", "File", "What", "Where", "The document's own words"]
    fill(book.create_sheet("Evidence"), [header, *evidence])
    book.save(path)


def fill(sheet: Any, rows: list[list[Any]]) -> None:
    for row_number, row in enumerate(rows, 1):
        for column, value in enumerate(row, 1):
            cell = sheet.cell(row_number, column, value)
            if isinstance(value, str):
                cell.data_type = "s"  # supplier text such as "=1+1" must never run as a formula
            cell.alignment = Alignment(wrap_text=True, vertical="top", horizontal="left")
            cell.font = Font(bold=row_number == 1)
    for column in range(1, len(rows[0]) + 1):
        longest = max(len(str(row[column - 1])) for row in rows)
        sheet.column_dimensions[get_column_letter(column)].width = min(max(longest + 2, 14), 60)
    sheet.freeze_panes = "B2"
    sheet.page_setup.orientation = "landscape"
    sheet.page_setup.fitToHeight = 0
    sheet.sheet_properties.pageSetUpPr = PageSetupProperties(fitToPage=True)


def main(folder: Path, out: Path) -> list[Quote]:
    here = Path(__file__).parent
    request = json.loads((here / "request.json").read_text(encoding="utf-8"))
    saved = json.loads((here / "model_replies.json").read_text(encoding="utf-8"))
    files = sorted(path for path in folder.iterdir() if path.suffix.lower() in READERS)
    quotes = compare(files, lambda name, lines: saved[name], request)
    out.mkdir(parents=True, exist_ok=True)
    write_workbook(quotes, request, out / "comparison.xlsx")
    for quote in quotes:
        total = quote.comparable_eur or "open questions"
        print(f"{quote.supplier}: offered EUR {quote.total_eur}, for everything requested: {total}")
        for question in quote.questions:
            print(f"  ask: {question}")
    return quotes


if __name__ == "__main__":
    base = Path(__file__).parent
    main(
        Path(sys.argv[1]) if len(sys.argv) > 1 else base / "quotes",
        Path(sys.argv[2]) if len(sys.argv) > 2 else base / "sample_output",
    )
