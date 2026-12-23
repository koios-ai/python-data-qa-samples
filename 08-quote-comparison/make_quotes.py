"""Write the four invented supplier quotes, one per file format, into quotes/."""

from pathlib import Path

from docx import Document
from openpyxl import Workbook
from reportlab.lib.pagesizes import A4
from reportlab.pdfgen.canvas import Canvas

HERE = Path(__file__).parent / "quotes"


def excel(path: Path) -> None:
    book = Workbook()
    sheet = book.worksheets[0]
    sheet.title = "Quote"
    rows: list[list[str | int | None]] = [
        ["Atlantic Bridge Travel", None],
        ["Lisbon and Sintra, 2 travellers, 4 nights", None],
        ["Item", "EUR"],
        ["Hotel Miradouro, double room, breakfast included", 920],
        ["Airport transfers, arrival and departure", 110],
        ["Lisbon city tour, half day", 130],
        ["Sintra day trip with guide", 240],
        ["City tax", 32],
        ["Total for the group", 1432],
    ]
    for row in rows:
        sheet.append(row)
    sheet.column_dimensions["A"].width = 52
    book.save(path)


def word(path: Path) -> None:
    doc = Document()
    doc.add_heading("Rio Azul Tours", 1)
    doc.add_paragraph("Your trip: Lisbon and Sintra, 2 travellers, 4 nights at Casa do Rio.")
    doc.add_paragraph("Price: EUR 598 per person in a double room.")
    doc.add_paragraph("Included:")
    for line in [
        "Daily breakfast",
        "Private airport transfers on arrival and departure",
        "Lisbon walking tour, 3 hours",
    ]:
        doc.add_paragraph(line, style="List Bullet")
    doc.add_paragraph("Not included:")
    for line in ["Sintra day trip, EUR 95 per person", "City tax, paid at the hotel"]:
        doc.add_paragraph(line, style="List Bullet")
    doc.save(str(path))


def pdf(path: Path) -> None:
    page = Canvas(str(path), pagesize=A4, invariant=1)
    y = 780
    for line in [
        "Costa Verde Incoming",
        "Offer: Lisbon and Sintra for 2 travellers",
        "3 nights at Hotel Alameda, double room",
        "Total price for the group: EUR 1.298,00",
        "Included:",
        "Buffet breakfast",
        "Arrival transfer only, the departure transfer is not included",
        "Guided Lisbon city tour",
        "Sintra day trip by minibus",
        "City tax",
    ]:
        page.drawString(60, y, line)
        y -= 24
    page.save()


EMAIL = """\
From: offers@tejo-connect.example
To: team@travel-agency.example
Subject: Lisbon and Sintra, May 2027
MIME-Version: 1.0
Content-Type: text/plain; charset="utf-8"

Hello,

thank you for your enquiry. Here is our offer for 2 travellers.
We have reserved 4 nights at Pensao Aurora in a double room.
The total for both travellers is USD 1,690.00.
The price includes breakfast every day.
Airport transfers are included in both directions.
A Lisbon city tour and a day trip to Sintra are included as well.
Travel insurance is not part of this offer.

Kind regards
Tejo Connect
"""


def main() -> None:
    HERE.mkdir(exist_ok=True)
    excel(HERE / "atlantic-bridge.xlsx")
    word(HERE / "rio-azul.docx")
    pdf(HERE / "costa-verde.pdf")
    (HERE / "tejo-connect.eml").write_text(EMAIL, encoding="utf-8", newline="\n")


if __name__ == "__main__":
    main()
