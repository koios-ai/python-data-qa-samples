"""Write the synthetic CSV fixtures byte for byte into fixtures/.

Usage: python make_fixtures.py [output_dir]

Each fixture imitates one way Excel (or a similar tool) saves a CSV file.
Lines end in CRLF, as Excel writes them. The expected values below were
worked out by hand; the tests check both scripts against them.
"""

from __future__ import annotations

import argparse
from dataclasses import dataclass
from pathlib import Path

HERE = Path(__file__).resolve().parent


@dataclass(frozen=True)
class Fixture:
    name: str
    saved_as: str  # how the file was produced, in a client's words
    encoding: str  # "utf-8-sig" writes the BOM that Excel's "CSV UTF-8" adds
    lines: tuple[str, ...]
    expected_total: str | None  # correct grand total; None = cannot be known
    expected_months: tuple[tuple[str, str], ...] = ()
    after_args: tuple[tuple[str, ...], ...] = ((),)  # fixed-script runs in the demo

    def to_bytes(self) -> bytes:
        return ("\r\n".join(self.lines) + "\r\n").encode(self.encoding)


FIXTURES = (
    Fixture(
        "00_us_baseline.csv",
        "Developer's own test file, US Excel 'CSV (Comma delimited)'",
        "utf-8",
        (
            "date,category,amount",
            "4/1/2026,Rent,1250.00",
            "4/3/2026,Office supplies,89.90",
            "4/7/2026,Software,49.00",
            "4/14/2026,Travel,312.40",
            "5/4/2026,Rent,1250.00",
            "5/12/2026,Software,49.00",
        ),
        "3000.30",
        (("2026-04", "1701.30"), ("2026-05", "1299.00")),
    ),
    Fixture(
        "01_excel_csv_utf8_bom.csv",
        "Excel 'CSV UTF-8 (Comma delimited)': adds a UTF-8 BOM",
        "utf-8-sig",
        (
            "date,category,amount",
            "4/1/2026,Rent,1250.00",
            "4/3/2026,Office supplies,89.90",
            "4/7/2026,Software,49.00",
            "4/14/2026,Travel,312.40",
            "4/24/2026,Café catering,145.50",
            "5/4/2026,Rent,1250.00",
            "5/12/2026,Software,49.00",
        ),
        "3145.80",
        (("2026-04", "1846.80"), ("2026-05", "1299.00")),
    ),
    Fixture(
        "02_excel_de_cp1252.csv",
        "German Excel 'CSV (Trennzeichen-getrennt)': Windows-1252, semicolons, decimal comma",
        "cp1252",
        (
            "date;category;amount",
            "01.04.2026;Miete;1250",
            "03.04.2026;Bürobedarf;89,90",
            "07.04.2026;Software;49",
            "14.04.2026;Reisekosten;312,40",
            "22.04.2026;Hardware;2480",
            "04.05.2026;Miete;1250",
            "19.05.2026;Bürobedarf;230,15",
        ),
        "5661.45",
        (("2026-04", "4181.30"), ("2026-05", "1480.15")),
    ),
    Fixture(
        "03_semicolon_utf8.csv",
        "Web tool export with ';' as separator (UTF-8, no BOM, ISO dates)",
        "utf-8",
        (
            "date;category;amount",
            "2026-04-01;Miete;1250.00",
            "2026-04-09;Software;49.00",
            "2026-04-16;Reisekosten;178.60",
            "2026-05-04;Miete;1250.00",
        ),
        "2727.60",
        (("2026-04", "1477.60"), ("2026-05", "1250.00")),
    ),
    Fixture(
        "04_decimal_comma.csv",
        'German-locale spreadsheet export: comma separator, amounts like "1.234,56" in quotes',
        "utf-8",
        (
            "date,category,amount",
            "2026-04-01,Miete,1250",
            '2026-04-03,Bürobedarf,"89,90"',
            "2026-04-07,Software,49",
            '2026-04-14,Reisekosten,"312,40"',
            '2026-04-22,Hardware,"2.480,00"',
            "2026-04-28,Bürobedarf,15",
            "2026-05-04,Miete,1250",
            '2026-05-06,Reisekosten,"64,80"',
            "2026-05-12,Software,49",
            '2026-05-19,Bürobedarf,"230,15"',
        ),
        "5790.25",
        (("2026-04", "4196.30"), ("2026-05", "1593.95")),
    ),
    Fixture(
        "05_german_dates.csv",
        "Export with German dates (03.04.2026 = 3 April), otherwise US format",
        "utf-8",
        (
            "date,category,amount",
            "03.04.2026,Miete,1250.00",
            "07.04.2026,Software,49.00",
            "11.04.2026,Reisekosten,312.40",
            "28.04.2026,Bürobedarf,89.90",
            "04.05.2026,Miete,1250.00",
        ),
        "2951.30",
        (("2026-04", "1701.30"), ("2026-05", "1250.00")),
    ),
    Fixture(
        "06_ambiguous_and_bad_rows.csv",
        "Hand-edited file: '1.500' meant as 1500, an 'n/a' amount, empty and ',,' rows",
        "utf-8",
        (
            "date,category,amount",
            "2026-04-01,Miete,1250",
            "2026-04-08,Hardware,1.500",
            "2026-04-15,Software,n/a",
            "",
            '2026-04-20,Bürobedarf,"42,50"',
            ",,",
        ),
        None,
        after_args=((), ("--decimal", "comma")),
    ),
)


def write_all(out_dir: Path) -> list[Path]:
    out_dir.mkdir(parents=True, exist_ok=True)
    written = []
    for fixture in FIXTURES:
        path = out_dir / fixture.name
        path.write_bytes(fixture.to_bytes())
        written.append(path)
    return written


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("output_dir", nargs="?", default=str(HERE / "fixtures"))
    args = parser.parse_args()
    for path in write_all(Path(args.output_dir)):
        print(f"wrote {path.name} ({path.stat().st_size} bytes)")


if __name__ == "__main__":
    main()
