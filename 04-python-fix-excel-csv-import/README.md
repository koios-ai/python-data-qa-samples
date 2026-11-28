# Excel CSV import fix: the old script under-reported a German file by EUR 3,177.25 without any warning

## The brief

"Our script `monthly_totals.py` adds up expenses per month and category from
CSV files saved in Excel. It works on our test file. With files from our
German office it either crashes (`KeyError`, `UnicodeDecodeError`) or runs
and gives a total that our accountant says is too low. Please fix it, show
us what was wrong, and make sure it cannot quietly give a wrong number again."

## What was delivered

- `before/monthly_totals.py`: the original script, unchanged, for comparison.
- `after/monthly_totals.py`: the fixed script, standard library only, 208 lines.
  - Encoding: UTF-8 with or without BOM, falls back to Windows-1252, `--encoding` override.
  - Delimiter: `csv.Sniffer` limited to `,` `;` TAB, checked against the header, `--delimiter` override.
  - Amounts: explicit rule `--decimal comma|dot|auto`; `auto` refuses ambiguous values such as `1.500`. Money is added as `Decimal`.
  - Dates: `2026-04-03`, `03.04.2026` (day first) and `4/3/2026` (US, month first).
  - No silent skipping: rejected rows are listed with line number and reason, the exit code is 1 and no output file is written.
  - Output format unchanged, so files that read the totals keep working.
- `FIX_NOTES.md`: symptom, root cause, fix and regression test for each problem.
- `fixtures/`: 7 synthetic CSV files, one per cause, written byte for byte by `make_fixtures.py`.
- `tests/`: pytest suite that proves each bug on the old script and the correct result on the new one.
- `demo.py` and `sample_output/`: both scripts on every fixture, with a side-by-side `comparison.md`.

## Results

From the committed demo run in `sample_output/` (see `sample_output/comparison.md`), amounts in EUR:

| Fixture | Old script | Fixed script |
|---|---|---|
| `00_us_baseline.csv` (developer's test file) | 3,000.30, correct | 3,000.30, same output file byte for byte |
| `01_excel_csv_utf8_bom.csv` | crash: `KeyError: 'date'` | 3,145.80 |
| `02_excel_de_cp1252.csv` | crash: `UnicodeDecodeError` (byte `0xfc`) | 5,661.45 |
| `03_semicolon_utf8.csv` | crash: `KeyError: 'amount'` | 2,727.60 |
| `04_decimal_comma.csv` | **2,613.00, exit code 0, no warning** | 5,790.25 |
| `05_german_dates.csv` | total right, but April shows 1,250.00 instead of 1,701.30 and a month `2026-28` appears | April 1,701.30 |
| `06_ambiguous_and_bad_rows.csv` | 1,251.50, exit code 0, no warning | exit code 1, lines 3 and 4 named, no output file |

- The old script handled 1 of 7 files. It crashed on 3 and gave a wrong result on 3 without any warning.
- Worst case, `04_decimal_comma.csv`: 5 of 10 rows were dropped by a `try/except`, and the total was too low by **EUR 3,177.25**.
- The fixed script gives the correct total on 6 of 7 files with exit code 0.
- On the 7th file it refuses to guess: `1.500` could be 1500 or 1.5, and `n/a` is not an amount. With `--decimal comma` it counts 2,792.50 and still names line 4 for a person to fix.

## Run it yourself

Python 3.11 or newer. The scripts need nothing else; the tests need pytest.
Start in the root of the cloned repository. The demo writes to a new folder
(`my_run` below); the committed copy of its output is in `sample_output/`.

Windows PowerShell:

```powershell
cd 04-python-fix-excel-csv-import
py -m pip install -r requirements.txt
py -m pytest -q
py demo.py my_run
py after\monthly_totals.py fixtures\04_decimal_comma.csv --out "$env:TEMP\totals.csv"
```

macOS / Linux:

```bash
cd 04-python-fix-excel-csv-import
python3 -m pip install -r requirements.txt
python3 -m pytest -q
python3 demo.py my_run
python3 after/monthly_totals.py fixtures/04_decimal_comma.csv --out /tmp/totals.csv
```

Options of the fixed script: `--encoding cp1252`, `--delimiter comma|semicolon|tab`,
`--decimal auto|comma|dot`. Exit codes: 0 = every row used, 1 = rows rejected,
2 = the file could not be read.

## How it was verified

```bash
python -m pytest -q   # 122 passed
ruff check .
ruff format --check .
```

122 tests. For every fixture one test reproduces the bug on `before/`
(the exact exception or the exact wrong number) and one shows the correct
result on `after/`. Further tests cover ambiguous amounts (`1.234`, `1,234`),
empty lines and `;;` rows, quoted fields containing semicolons, wrong field
counts, encoding overrides and unreadable files. Other tests check that the
committed fixtures and `sample_output/` match what the scripts produce today,
and that every number in this README comes from a real run.

## Limits

- Columns must be named `date`, `category` and `amount` (any case, any order, extra columns allowed).
- Encoding detection knows UTF-8 and Windows-1252 only. A file in another code page that happens to decode as Windows-1252 needs `--encoding`.
- Slash dates are read US-style, month first, as US Excel writes them (`4/3/2026` = 3 April). A UK file with `03/04/2026` for 3 April would be read as 4 March, so UK files need ISO or dotted dates. Two-digit years and times are rejected, not guessed.
- One decimal rule per run. A file that mixes `1.500` meaning 1500 with `1.5` meaning 1.5 has to be corrected by hand.
- No currency conversion. A `€` sign is ignored; other currency codes are rejected.
- Excel's `sep=;` first line is not supported.

## Kurzfassung (Deutsch)

Ein kleines Python-Skript summiert Ausgaben pro Monat und Kategorie aus
Excel-CSV-Dateien. Mit Dateien aus deutschem Excel stürzte es ab (BOM,
Windows-1252, Semikolon) oder lieferte ohne Warnung falsche Zahlen: Beträge
mit Dezimalkomma wie „89,90“ wurden stillschweigend übersprungen, die Summe
war um 3.177,25 EUR zu niedrig, und „03.04.2026“ landete im März. Die
korrigierte Version erkennt Kodierung und Trennzeichen, rechnet mit `Decimal`,
lehnt mehrdeutige Werte wie „1.500“ ab und meldet jede fehlerhafte Zeile mit
Zeilennummer und Exit-Code 1. Jeder Fehler ist mit einer eigenen Testdatei
und einem Regressionstest belegt.

---
Self-directed sample on synthetic data, not client work.

AI disclosure: I work with AI coding tools, which do most of the implementation and drafting. Every result is tested before delivery, and I remain accountable for it.
