"""Write the four invented supplier quotes, one per file format, into quotes/."""

from pathlib import Path

from docx import Document
from openpyxl import Workbook

HERE = Path(__file__).parent / "quotes"


def write_text_pdf(path: Path, lines: list[str]) -> None:
    """Write a minimal single-page A4 PDF using standard Helvetica (or an empty rectangle when lines is empty)."""
    if lines:
        ops = ["BT", "/F1 12 Tf"]
        y = 780
        for line in lines:
            escaped = line.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
            ops.append(f"1 0 0 1 60 {y} Tm ({escaped}) Tj")
            y -= 24
        ops.append("ET")
        stream = ("\n".join(ops) + "\n").encode("ascii")
    else:
        stream = b"10 10 100 100 re S\n"

    objects = [
        b"1 0 obj\n<< /Type /Catalog /Pages 2 0 R >>\nendobj\n",
        b"2 0 obj\n<< /Type /Pages /Kids [3 0 R] /Count 1 >>\nendobj\n",
        (
            b"3 0 obj\n<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] "
            b"/Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>\nendobj\n"
        ),
        b"4 0 obj\n<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>\nendobj\n",
        f"5 0 obj\n<< /Length {len(stream)} >>\nstream\n".encode("ascii") + stream + b"endstream\nendobj\n",
    ]
    out = bytearray(b"%PDF-1.4\n")
    offsets = [0]
    for obj in objects:
        offsets.append(len(out))
        out.extend(obj)
    xref_pos = len(out)
    out.extend(f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode("ascii"))
    for offset in offsets[1:]:
        out.extend(f"{offset:010d} 00000 n \n".encode("ascii"))
    out.extend(f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref_pos}\n%%EOF\n".encode("ascii"))
    path.write_bytes(bytes(out))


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
    write_text_pdf(
        path,
        [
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
        ],
    )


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
