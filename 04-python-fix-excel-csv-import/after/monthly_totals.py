"""Print and save monthly totals per category from an Excel CSV export (FIXED VERSION).

Reads UTF-8 (with or without BOM) and Windows-1252 files with comma, semicolon or tab
delimiters and decimal comma or dot. Bad rows are reported with their line number, never
skipped. Exit 0 = all rows used, 1 = rows rejected (no output file), 2 = unreadable file.
"""

import argparse
import csv
import io
import re
import sys
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path

REQUIRED = ("date", "category", "amount")
DELIMITERS = ",;\t"
SEPARATORS = {"comma": ",", "semicolon": ";", "tab": "\t"}
DATE_FORMATS = {"-": "%Y-%m-%d", ".": "%d.%m.%Y", "/": "%m/%d/%Y"}
NUMBER = re.compile(r"-?\d+(?:[.,]\d+)*")


class InputError(Exception):
    """The file as a whole cannot be read (exit code 2)."""


@dataclass
class Result:
    totals: dict[tuple[str, str], Decimal] = field(default_factory=dict)
    rejected: list[tuple[int, str]] = field(default_factory=list)
    accepted: int = 0
    blank: int = 0
    encoding: str = ""
    delimiter: str = ""


def decode(data: bytes, encoding: str | None) -> tuple[str, str]:
    """Explicit --encoding wins; otherwise UTF-8 (BOM removed), then Windows-1252."""
    for candidate in [encoding] if encoding else ["utf-8-sig", "cp1252"]:
        try:
            text = data.decode(candidate)
        except (UnicodeDecodeError, LookupError) as exc:
            last_error = exc
            continue
        if candidate == "utf-8-sig":
            candidate = "utf-8 with BOM" if data.startswith(b"\xef\xbb\xbf") else "utf-8"
        return text, candidate
    raise InputError(f"cannot decode the file ({last_error}); pass --encoding")


def header_names(cells: list[str]) -> list[str]:
    return [cell.strip().lstrip("\ufeff").strip().lower() for cell in cells]


def detect_delimiter(text: str) -> str:
    """Let csv.Sniffer suggest , ; or TAB, then keep the first that yields the columns."""
    try:
        guess = csv.Sniffer().sniff(text[:4096], delimiters=DELIMITERS).delimiter
    except csv.Error:
        guess = ","
    header = text.splitlines()[0] if text else ""
    for delimiter in [guess, *(d for d in DELIMITERS if d != guess)]:
        if set(REQUIRED) <= set(header_names(next(csv.reader([header], delimiter=delimiter)))):
            return delimiter
    raise InputError(f"no delimiter (, ; TAB) gives the columns {', '.join(REQUIRED)}: {header!r}")


def guess_decimal(digits: str, raw: str) -> str:
    """Decide the decimal mark for one value; refuse when it cannot be known."""
    last_dot, last_comma = digits.rfind("."), digits.rfind(",")
    if last_dot < 0 and last_comma < 0:
        return "dot"  # whole number: both rules give the same value
    if last_dot >= 0 and last_comma >= 0:
        return "comma" if last_comma > last_dot else "dot"
    mark = "." if last_dot >= 0 else ","
    if digits.count(mark) > 1:  # 1.234.567: repeated mark is a thousands separator
        return "comma" if mark == "." else "dot"
    if len(digits) - digits.index(mark) - 1 == 3 and not digits.startswith("0"):
        raise ValueError(f"ambiguous amount {raw!r}: pass --decimal comma or --decimal dot")
    return "dot" if mark == "." else "comma"


def parse_amount(raw: str, decimal: str = "auto") -> Decimal:
    """Parse '1.234,56' (comma), '1,234.56' (dot) or '1234' into an exact Decimal."""
    text = raw.strip().replace("€", "").replace("\u00a0", "").replace(" ", "")
    if not NUMBER.fullmatch(text):
        raise ValueError(f"not an amount: {raw!r}")
    sign, digits = ("-", text[1:]) if text.startswith("-") else ("", text)
    if decimal == "auto":
        decimal = guess_decimal(digits, raw)
    mark, group = (",", ".") if decimal == "comma" else (".", ",")
    whole, _, fraction = digits.partition(mark)
    if mark in fraction or group in fraction:
        raise ValueError(f"amount {raw!r} does not match --decimal {decimal}")
    groups = whole.split(group)
    if len(groups) > 1 and (len(groups[0]) > 3 or any(len(g) != 3 for g in groups[1:])):
        raise ValueError(f"amount {raw!r} does not match --decimal {decimal}")
    return Decimal(sign + "".join(groups) + ("." + fraction if fraction else ""))


def parse_date(raw: str) -> date:
    """2026-04-03 (ISO), 03.04.2026 (German, day first) or 4/3/2026 (US, month first)."""
    text = raw.strip()
    for separator, pattern in DATE_FORMATS.items():
        if separator in text:
            try:
                return datetime.strptime(text, pattern).date()
            except ValueError:
                break
    raise ValueError(f"unrecognised date {raw!r} (use 2026-04-03, 03.04.2026 or 4/3/2026)")


def monthly_totals(
    path: str | Path, *, encoding: str | None = None, delimiter: str | None = None, decimal: str = "auto"
) -> Result:
    """Read one CSV file; file-level problems raise InputError, row problems are collected."""
    text, used_encoding = decode(Path(path).read_bytes(), encoding)
    result = Result(encoding=used_encoding, delimiter=delimiter or detect_delimiter(text))
    reader = csv.reader(io.StringIO(text, newline=""), delimiter=result.delimiter)
    header = header_names(next(reader, []))
    missing = [name for name in REQUIRED if name not in header]
    if missing:
        raise InputError(f"missing column(s) {', '.join(missing)} in header {header}")
    column = {name: header.index(name) for name in REQUIRED}
    totals: defaultdict[tuple[str, str], Decimal] = defaultdict(Decimal)
    try:
        for row in reader:
            if not any(cell.strip() for cell in row):
                result.blank += 1  # empty line or Excel's ';;' filler row
                continue
            try:
                if len(row) != len(header):
                    raise ValueError(f"expected {len(header)} fields, found {len(row)}")
                day = parse_date(row[column["date"]])
                category = row[column["category"]].strip()
                if not category:
                    raise ValueError("empty category")
                amount = parse_amount(row[column["amount"]], decimal)
            except ValueError as exc:
                result.rejected.append((reader.line_num, f"{exc} | {result.delimiter.join(row)}"))
                continue
            totals[(f"{day:%Y-%m}", category)] += amount
            result.accepted += 1
    except csv.Error as exc:
        raise InputError(f"line {reader.line_num}: {exc}") from exc
    result.totals = dict(totals)
    return result


def cents(amount: Decimal) -> Decimal:
    """Round money for display the commercial way: 0.005 -> 0.01 (not half-to-even)."""
    return amount.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def print_report(result: Result) -> None:
    print(f"{'month':<8} {'category':<20} {'total':>10}")
    for (month, category), total in sorted(result.totals.items()):
        print(f"{month:<8} {category:<20} {cents(total):>10}")
    print(f"{'TOTAL':<29} {cents(sum(result.totals.values(), Decimal(0))):>10}")
    if result.rejected:
        print(f"INCOMPLETE: {len(result.rejected)} row(s) rejected, not included above")


def write_csv(path: str | Path, totals: dict[tuple[str, str], Decimal]) -> None:
    """Same format as the original script. Written to a temp file, then renamed into place."""
    temp = Path(f"{path}.tmp")
    with open(temp, "w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow(["month", "category", "total"])
        for (month, category), total in sorted(totals.items()):
            writer.writerow([month, category, cents(total)])
    temp.replace(path)  # atomic rename on the same drive


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("csv_file")
    parser.add_argument("--out", help="write totals to this CSV (only if no row was rejected)")
    parser.add_argument("--encoding", help="e.g. utf-8, cp1252 (default: detect)")
    parser.add_argument("--delimiter", choices=SEPARATORS, help="default: detect")
    parser.add_argument("--decimal", choices=["auto", "comma", "dot"], default="auto")
    args = parser.parse_args(argv)
    if args.out and Path(args.out).resolve() == Path(args.csv_file).resolve():
        parser.error("--out must not overwrite the input file")  # exit code 2
    args.delimiter = SEPARATORS.get(args.delimiter)
    options = {name: getattr(args, name) for name in ("encoding", "delimiter", "decimal")}
    try:
        result = monthly_totals(args.csv_file, **options)
    except (InputError, OSError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    print_report(result)
    for line, reason in result.rejected:
        print(f"line {line}: rejected: {reason}", file=sys.stderr)
    summary = f"rows used: {result.accepted}, rejected: {len(result.rejected)}, "
    summary += f"empty lines skipped: {result.blank}; encoding {result.encoding}, "
    print(f"{summary}delimiter {result.delimiter!r}, decimal {args.decimal}", file=sys.stderr)
    if result.rejected and args.out:
        Path(args.out).unlink(missing_ok=True)  # an older totals file must not look current
        print("output file not written (older copy removed): rows were rejected", file=sys.stderr)
    elif args.out:
        write_csv(args.out, result.totals)
    return 1 if result.rejected else 0


if __name__ == "__main__":
    sys.exit(main())
