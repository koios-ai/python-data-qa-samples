import json
import re
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
from docx import Document
from openpyxl import load_workbook
from reportlab.pdfgen import canvas

import compare
import make_quotes
from compare import Line, amounts, check_item, check_reply, find_line, read_document

HERE = Path(__file__).parent.parent
REQUEST = json.loads((HERE / "request.json").read_text(encoding="utf-8"))
REPLIES = json.loads((HERE / "model_replies.json").read_text(encoding="utf-8"))


def lines(*texts: str, heading: str = "") -> list[Line]:
    return [Line(where=f"line {n}", text=text, heading=heading) for n, text in enumerate(texts, 1)]


def cells(path: Path) -> dict[str, list[tuple[Any, ...]]]:
    book = load_workbook(path)
    return {sheet.title: list(sheet.iter_rows(values_only=True)) for sheet in book}


def reply(**changes: Any) -> dict[str, Any]:
    return {**json.loads(json.dumps(REPLIES["atlantic-bridge.xlsx"])), **changes}


def checked(raw: Any) -> compare.Quote:
    file = "atlantic-bridge.xlsx"
    return check_reply(file, raw, read_document(HERE / "quotes" / file), REQUEST)


# --- the demo and every number in the README ---


def test_demo_matches_the_readme_and_the_saved_workbook(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    quotes = compare.main(HERE / "quotes", tmp_path)
    readme = (HERE / "README.md").read_text(encoding="utf-8")
    assert capsys.readouterr().out.strip() in readme
    questions = sum(len(quote.questions) for quote in quotes)
    assert len(quotes) == 4 and questions == 4
    assert readme.splitlines()[0].endswith("4 quotes in 4 formats, 4 open questions found")
    assert cells(tmp_path / "comparison.xlsx") == cells(HERE / "sample_output" / "comparison.xlsx")


def test_every_piece_of_evidence_is_in_its_document(tmp_path: Path) -> None:
    for quote in compare.main(HERE / "quotes", tmp_path):
        document = {(line.where, line.text) for line in read_document(HERE / "quotes" / quote.file)}
        assert quote.evidence
        assert all((where, text) in document for _, where, text in quote.evidence)


def test_quotes_can_be_rebuilt(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(make_quotes, "HERE", tmp_path / "quotes")
    make_quotes.main()
    for path in (HERE / "quotes").iterdir():
        assert read_document(tmp_path / "quotes" / path.name) == read_document(path)


# --- reading ---


def test_word_tables_are_read_in_place(tmp_path: Path) -> None:
    doc = Document()
    doc.add_paragraph("Not included:")
    table = doc.add_table(rows=1, cols=2)
    table.cell(0, 0).text, table.cell(0, 1).text = "City tax", "EUR 32"
    doc.save(str(tmp_path / "q.docx"))
    last = read_document(tmp_path / "q.docx")[-1]
    assert (last.text, last.heading) == ("City tax | EUR 32", "Not included:")


def test_section_titles_without_a_colon_are_headings(tmp_path: Path) -> None:
    doc = Document()
    doc.add_paragraph("Rates do not include")
    doc.add_paragraph("City tax")
    doc.add_heading("Services at your own cost", 2)
    doc.add_paragraph("Breakfast")
    doc.save(str(tmp_path / "q.docx"))
    document = read_document(tmp_path / "q.docx")
    assert [line.heading for line in document[1::2]] == ["Rates do not include", "Services at your own cost"]


def test_scan_and_unknown_type_are_reported_without_stopping_the_rest(tmp_path: Path) -> None:
    page = canvas.Canvas(str(tmp_path / "scan.pdf"))
    page.rect(10, 10, 100, 100)
    page.save()
    (tmp_path / "quote.txt").write_text("hello", encoding="utf-8")
    good = HERE / "quotes" / "atlantic-bridge.xlsx"
    paths = [tmp_path / "scan.pdf", tmp_path / "quote.txt", good]
    quotes = compare.compare(paths, lambda name, _: REPLIES[name], REQUEST)
    assert "no readable text" in quotes[0].questions[0]
    assert "unsupported file type" in quotes[1].questions[0]
    assert quotes[2].comparable_eur == Decimal("1432.00")
    compare.write_workbook(quotes, REQUEST, tmp_path / "out.xlsx")
    assert cells(tmp_path / "out.xlsx")["Comparison"][1][1] == "not confirmed"


# --- checking ---


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("EUR 1.298,00", {"1298"}),
        ("USD 1,690.00", {"1690"}),
        ("1 432 EUR", {"1432"}),
        ("1432.5", {"1432.5"}),
        ("12 May 2027", {"12", "2027"}),
        ("none", set()),
    ],
)
def test_amounts(text: str, expected: set[str]) -> None:
    assert amounts(text) == {Decimal(value) for value in expected}


def test_a_citation_must_match_whole_words() -> None:
    assert find_line("Total: EUR 143", lines("Total: EUR 1432")) is None
    assert find_line("  total:  eur 1432 ", lines("Total: EUR 1432")) is not None
    assert find_line("", lines("Total: EUR 1432")) is None


@pytest.mark.parametrize(
    ("total", "reason"),
    [
        ({"value": "1342", "quote": "Total for the group | 1432"}, "amount is not in"),
        ({"value": "1300", "quote": "Special price 1300"}, "does not exist"),
        ({"value": "920", "quote": "Hotel Miradouro, double room, breakfast included | 920"}, "not a total"),
        ({"value": "1432", "currency": "USD", "quote": "Total for the group | 1432"}, "currency is not clear"),
        ({"value": "1432", "per_person": True, "quote": "Total for the group | 1432"}, "per person or per group"),
    ],
)
def test_a_wrong_total_becomes_a_question(total: dict[str, Any], reason: str) -> None:
    quote = checked(reply(total={"currency": "EUR", "per_person": False, **total}))
    assert quote.total is None and quote.comparable_eur is None
    assert reason in quote.questions[0]


@pytest.mark.parametrize(
    ("text", "reason"),
    [
        ("Total hotel price: EUR 600", "one service only"),
        ("Price for airport transfers: EUR 600", "one service only"),
        ("Total EUR 600 per adult", "per person or per group"),
        ("Total EUR 600 per room", "per person or per group"),
        ("Total EUR 600/night", "per person or per group"),
        ("Total 600 AUD, Europe office", "currency is not clear"),
        ("Total A$600", "currency is not clear"),
        ("Total EUR 600 or USD 660", "more than one amount"),
    ],
)
def test_a_doubtful_total_becomes_a_question(text: str, reason: str) -> None:
    total = compare.Total(value=Decimal(600), currency="EUR", per_person=False, quote=text)
    document = lines(text)
    assert reason in str(compare.total_problem(total, document[0], document, REQUEST))


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Total for 2 travellers: EUR 1432", {"1432"}),
        ("1.298,00 € for 2 travellers", {"1298"}),
        ("Total for 2 travellers | 1432", {"1432"}),
        ("Total EUR 1 432 for 4 nights", {"1432"}),
        ("Total EUR 600 or EUR 700", {"600", "700"}),
        ("Total for the group | EUR | 1432", {"1432"}),
        ("Total for the group | 1432 | EUR", {"1432"}),
        ("Total in EUR for 2 travellers", set()),
    ],
)
def test_only_money_counts_as_a_price(text: str, expected: set[str]) -> None:
    assert compare.prices(text) == {Decimal(value) for value in expected}
    document = lines(text, "All prices in EUR")
    count = compare.Total(value=Decimal(2), currency="EUR", per_person=False, quote=text)
    assert compare.total_problem(count, document[0], document, REQUEST)


def test_the_price_of_one_service_is_not_a_second_total() -> None:
    document = lines("Total for the group: EUR 1000", "City tax price: EUR 32")
    total = compare.Total(value=Decimal(1000), currency="EUR", per_person=False, quote=document[0].text)
    assert compare.total_problem(total, document[0], document, REQUEST) is None


def test_the_price_of_an_included_service_is_not_added() -> None:
    raw = reply()
    raw["items"][-1]["price"] = {"value": "32", "currency": "EUR", "per_person": False}
    quote = checked(raw)
    assert quote.items["City tax"].price is None and quote.comparable_eur == Decimal("1432.00")


def test_an_exclusion_the_model_did_not_cite_is_found() -> None:
    document = [*lines("Breakfast", heading="Included:"), *lines("Breakfast is not included")]
    item = compare.Item(item="Breakfast", status="included", quote="Breakfast")
    cell = check_item("Breakfast", ["breakfast"], [item], document)
    assert (cell.status, cell.text) == ("check", "Breakfast is not included")


def test_the_offered_total_uses_the_offered_number_of_travellers() -> None:
    file = "rio-azul.docx"
    document = [
        line.model_copy(update={"text": line.text.replace("2 travellers", "3 travellers")})
        for line in read_document(HERE / "quotes" / file)
    ]
    raw = json.loads(json.dumps(REPLIES[file]).replace("2 travellers", "3 travellers"))
    raw["travellers"]["value"] = "3"
    assert check_reply(file, raw, document, REQUEST).total_eur == Decimal("1794.00")
    raw["travellers"]["value"] = "4"
    assert check_reply(file, raw, document, REQUEST).total_eur is None


@pytest.mark.parametrize(
    "second",
    [
        "Total with guide EUR 700",
        "Total price including breakfast EUR 700",
        "Price for hotel, breakfast and transfers EUR 700",
    ],
)
def test_two_totals_become_a_question(second: str) -> None:
    document = lines("Total EUR 600", second)
    total = compare.Total(value=Decimal(600), currency="EUR", per_person=False, quote="Total EUR 600")
    assert "more than one" in str(compare.total_problem(total, document[0], document, REQUEST))


def test_a_hotel_that_is_not_in_the_cited_line_becomes_a_question() -> None:
    quote = checked(reply(hotel={"name": "Grand Hotel", "quote": "City tax | 32"}))
    assert quote.hotel is None and quote.questions == ["Which hotel is offered?"]


def test_a_wrong_number_of_nights_becomes_a_question() -> None:
    wrong = {"value": "5", "quote": "Lisbon and Sintra, 2 travellers, 4 nights"}
    quote = checked(reply(nights=wrong))
    assert quote.nights is None and quote.questions == ["How many nights does the price cover?"]


@pytest.mark.parametrize(
    ("text", "heading", "claimed", "expected"),
    [
        ("City tax", "Included:", "included", "included"),
        ("City tax", "Not included:", "included", "check"),
        ("City tax not included", "", "included", "check"),
        ("City tax", "Included:", "not included", "check"),
        ("City tax", "Exclusions", "included", "check"),
        ("City tax cannot be included", "", "included", "check"),
        ("City tax isn\u2019t included", "", "included", "check"),
        ("City tax at own expense", "", "included", "check"),
        ("City tax, payable locally", "", "included", "check"),
        ("City tax, paid at the hotel", "Not included:", "not included", "not included"),
    ],
)
def test_included_must_agree_with_the_document(text: str, heading: str, claimed: str, expected: str) -> None:
    item = compare.Item.model_validate({"item": "City tax", "status": claimed, "quote": text})
    assert check_item("City tax", ["city tax"], [item], lines(text, heading=heading)).status == expected


def test_contradicting_answers_and_unrelated_citations_are_not_trusted() -> None:
    document = [*lines("City tax", heading="Included:"), *lines("City tax for children", heading="Not included:")]
    both = [
        compare.Item(item="City tax", status="included", quote="City tax"),
        compare.Item(item="City tax", status="not included", quote="City tax for children"),
    ]
    assert check_item("City tax", ["city tax"], both, document).status == "check"
    unrelated = [compare.Item(item="City tax", status="included", quote="Breakfast")]
    assert check_item("City tax", ["city tax"], unrelated, lines("Breakfast")).status == "not mentioned"


def test_an_item_the_model_missed_is_found_in_the_document() -> None:
    items = [item for item in REPLIES["atlantic-bridge.xlsx"]["items"] if item["item"] != "City tax"]
    quote = checked(reply(items=items))
    assert quote.items["City tax"].status == "check"
    assert quote.questions == ['City tax: please confirm. The offer says "City tax | 32".']


def test_extra_prices_are_added_for_the_whole_group() -> None:
    document = lines(
        "Rio", "Total EUR 1000 for 2 travellers, 4 nights at Casa Rio", "Breakfast, transfers and city tour"
    )
    document += lines("Sintra day trip, EUR 95 per person", "City tax EUR 10", heading="Not included:")
    count = {"quote": document[1].text}
    raw = {
        "supplier": "Rio",
        "total": {"value": "1000", "currency": "EUR", "per_person": False, **count},
        "hotel": {"name": "Casa Rio", "quote": document[1].text},
        "nights": {"value": 4, **count},
        "travellers": {"value": 2, **count},
        "items": [
            *({"item": n, "status": "included", "quote": document[2].text} for n in list(REQUEST["items"])[:3]),
            {
                "item": "Sintra day trip",
                "status": "not included",
                "quote": document[3].text,
                "price": {"value": "95", "currency": "EUR", "per_person": True},
            },
            {
                "item": "City tax",
                "status": "not included",
                "quote": document[4].text,
                "price": {"value": "10", "currency": "EUR", "per_person": False},
            },
        ],
    }
    quote = check_reply("rio.docx", raw, document, REQUEST)
    assert quote.questions == []
    assert quote.comparable_eur == Decimal("1200.00")
    pounds = [line.model_copy(update={"text": line.text.replace("tax EUR", "tax GBP")}) for line in document]
    foreign = json.loads(json.dumps(raw).replace("tax EUR", "tax GBP"))
    foreign["items"][-1]["price"]["currency"] = "GBP"
    quote = check_reply("rio.docx", foreign, pounds, REQUEST)
    assert quote.comparable_eur is None and quote.questions == ["Which exchange rate applies to GBP?"]
    raw["items"][-1]["price"]["value"] = "11"  # type: ignore[index]
    assert check_reply("rio.docx", raw, document, REQUEST).questions == [
        "City tax: what does it cost? It is not included."
    ]


def test_missing_exchange_rate_and_unusable_reply() -> None:
    file = "tejo-connect.eml"
    request = {**REQUEST, "example_rates_to_eur": {}}
    quote = check_reply(file, REPLIES[file], read_document(HERE / "quotes" / file), request)
    assert quote.total_eur is None and "Which exchange rate applies to USD?" in quote.questions
    assert "unusable" in checked({"supplier": "x"}).questions[0]


def test_supplier_text_never_becomes_a_formula(tmp_path: Path) -> None:
    quote = compare.Quote(file="x.pdf", supplier="=1+1", questions=["=HYPERLINK(1)"])
    compare.write_workbook([quote], REQUEST, tmp_path / "out.xlsx")
    book = load_workbook(tmp_path / "out.xlsx")
    assert book["Comparison"]["B1"].data_type == "s"
    assert book["Questions"]["B2"].data_type == "s"


def test_readme_test_count(request: pytest.FixtureRequest) -> None:
    match = re.search(r"# (\d+) passed", (HERE / "README.md").read_text(encoding="utf-8"))
    if len({item.path for item in request.session.items}) == 1 and not request.config.option.keyword:
        assert match and int(match[1]) == request.session.testscollected
