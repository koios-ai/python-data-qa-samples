# Messy expense workbook: 484 sheet rows read, 436 clean rows out, 19 held for your decision, nothing guessed

## The brief

"Our monthly expense sheet is a mess. Dates come in two formats, some amounts
use commas and some use points, and the same supplier is spelled five ways.
Some entries were pasted twice. Excel keeps dropping the leading zeros from
our entry IDs. We need one clean sheet we can total and import, a list of what
was changed, and nothing guessed where you are not sure."

## What was delivered

- `sample_output/expenses_clean.xlsx`, one workbook with four sheets:
  - `clean`: the rows ready to use. IDs are text, dates are real dates,
    amounts are numbers with 2 decimals. Header frozen, filter on.
  - `needs_review`: each held row exactly as it was, with the reason and one
    plain question for the client.
  - `change_log`: every change as row, column, before, after and rule.
  - `summary`: counts, the reconciliation line, totals in exact cents, totals
    by category, and the input file's SHA-256 fingerprint.
- `sample_output/expenses_clean.csv`: the `clean` sheet as UTF-8 CSV (ISO
  dates, point decimals) for import tools. The CSV keeps `00417`, but Excel
  drops the leading zeros when a CSV is opened by double-click, so people
  should open the `.xlsx`.
- `sample_output/REPORT.md`: a one-paragraph note to the client.
- `clean_expenses.py`: the cleaner. All rules sit in one `RULES` block at the
  top of the file, so another client's lists and formats are a small edit.
- `make_raw_workbook.py`: rebuilds the synthetic input `data/expenses_raw.xlsx`
  from a fixed seed.
- `tests/test_clean_expenses.py`: the checks listed below.

The 8 agreed rules:

| Rule | What it does |
|---|---|
| R1 | Trims and collapses spaces, including non-breaking spaces. Text that Excel could run as a formula (starting with `=`, `+`, `-`, `@`, a tab or a carriage return) is held. |
| R2 | Skips fully blank rows and logs each one. |
| R3 | Entry IDs are 1 to 5 digits, padded with leading zeros and stored as text: `417` becomes `00417`. |
| R4 | Dates in ISO (`2026-03-05`), German (`05.03.2026`) or real Excel date cells. Anything else is held. |
| R5 | Amounts with a decimal comma or point; thousands marks, `€` and `EUR` removed; at most 2 decimals. `1.250` or `1,250` could mean two things, so they are held. |
| R6 | Categories matched to the agreed list, ignoring case; two German aliases. |
| R7 | Suppliers matched to the supplier list, ignoring case. A near miss is held with a suggestion, never changed. |
| R8 | Rows identical after cleaning are duplicates and removed. Rows that share an ID but differ are all held. |

## Results

From `python clean_expenses.py data/expenses_raw.xlsx sample_output`:

| | Rows |
|---|---|
| Sheet rows read | 484 |
| Blank rows skipped | 11 |
| Data rows in | 473 |
| Clean rows | 436 |
| Duplicates removed | 18 |
| Held for the client's decision | 19 |
| Reconciliation | 473 = 436 + 18 + 19 |

- Clean total: EUR 314,573.94, summed in whole cents.
- Removing the duplicates keeps EUR 19,110.35 from being counted twice.
- 1,001 cell changes are logged, each with the rule that made it.
- 99 entry IDs were padded back to 5-digit text: 80 had been stored as
  numbers, 19 were short text such as `417`.
- 6 of the held rows share an entry ID with a different amount, date or
  supplier. All versions are held; none is picked.
- The input workbook is byte-for-byte unchanged, checked by hash before and
  after the run.

## Run it yourself

Windows PowerShell:

```powershell
cd 02-data-cleanup-expenses
py -m pip install -r requirements.txt
py clean_expenses.py data\expenses_raw.xlsx my_output
py -m pytest -q
```

macOS / Linux:

```bash
cd 02-data-cleanup-expenses
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python clean_expenses.py data/expenses_raw.xlsx my_output
python -m pytest -q
```

Using `sample_output` as the output folder reproduces the committed files.
The tool only replaces its own three output files and refuses a folder that
holds anything else. `python make_raw_workbook.py data/expenses_raw.xlsx`
rebuilds the input.

## How it was verified

`python -m pytest -q` reports 88 passed. The tests check each rule on its own,
that every source row lands in exactly one place, the reconciliation line,
exact cent totals (also under a low Decimal precision), that the input file's
hash does not change, that leading-zero IDs survive in both the workbook and
the CSV, the workbook formatting, the row limit, that a wrong header creates
no output, that the committed `sample_output` matches a fresh run, and that
every number in this README and in `REPORT.md` matches the code's output.
`ruff check .` and `ruff format --check .` pass.

## Limits

- One sheet named `Expenses` with the six agreed columns in a fixed order.
  Another layout needs its rules agreed first.
- Up to 20,000 rows per run; larger files are refused, not cut short.
- No fuzzy matching and no guessing. Held rows wait for the client's answer.
- Formulas in the input are read as their last saved values.
- Euro amounts only. No currency conversion, VAT or receipt checks.
- Synthetic data with invented supplier names. Run time was not measured and
  is not a delivery quote.

## Kurzfassung (Deutsch)

Eine unordentliche Ausgabenliste mit 484 Zeilen wurde nach 8 vereinbarten
Regeln bereinigt: 436 saubere Zeilen, 18 Duplikate entfernt, 19 Zeilen zur
Entscheidung durch den Kunden markiert. Deutsche und ISO-Datumsangaben,
Dezimalkommas, Tausenderpunkte und Schreibweisen von Lieferanten und Kategorien
wurden vereinheitlicht, führende Nullen der Belegnummern bleiben erhalten. Jede
Änderung steht im Änderungsprotokoll, nichts wurde geraten, und die
Originaldatei bleibt unverändert. Die Summe der sauberen Zeilen beträgt
314.573,94 EUR, exakt in Cent gerechnet.

---
Self-directed sample on synthetic data, not client work.

AI disclosure: I work with AI coding tools, which do most of the implementation and drafting. Every result is tested before delivery, and I remain accountable for it.
