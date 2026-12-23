# Python fixes, Excel/CSV cleanup and website QA: eight runnable samples

[![tests](https://github.com/koios-ai/python-data-qa-samples/actions/workflows/tests.yml/badge.svg)](https://github.com/koios-ai/python-data-qa-samples/actions/workflows/tests.yml)

Each folder is a small, finished job of the kind I take on: a short brief, the
delivered code, the actual output, and the tests that prove it. Every number
in a README comes from a real run and is checked by a test, and the tests run
on every push on Windows and Linux.

| Sample | Service | Result |
|---|---|---|
| [01 · API export bug fix](01-python-fix-api-pagination/) | Python fix | Export script wrote 100 of 250 orders without any error. Fixed, with a regression test. |
| [02 · Expense sheet cleanup](02-data-cleanup-expenses/) | Excel/CSV cleanup | 484 messy sheet rows read, 436 clean rows out, 18 duplicates removed, 19 rows held for a decision. |
| [03 · Website QA report](03-web-qa-demo-shop/) | Website QA | 10 scripted browser checks on a demo shop, 5 bugs reported with steps and screenshots, then a retest after fixes. |
| [04 · German Excel CSV import fix](04-python-fix-excel-csv-import/) | Python fix | Script under-reported a German Excel file by EUR 3,177.25 without warning. Fixed for BOM, cp1252, semicolons and decimal commas. |
| [05 · Merge and reconcile three exports](05-excel-merge-reconcile/) | Excel/CSV cleanup | Orders, payments and CRM merged into one workbook: 200 orders and 210 payment rows reconciled by fixed rules, 9 exceptions listed. |
| [06 · Daily API-to-Excel sync](06-api-to-spreadsheet-sync/) | Python automation | Pulls new tickets from a REST API into Excel every morning: 120 on day 1, then 8 new and 3 changed, with 0 duplicate rows. |
| [07 · Verified website briefs](07-verified-website-briefs/) | Python automation | Reads company websites and keeps only facts backed by a real sentence: 10 kept, 6 unsupported ones dropped, 1 broken site skipped. |
| [08 · Supplier quote comparison](08-quote-comparison/) | Python automation | Four supplier quotes in Excel, Word, PDF and e-mail become one comparison: 1 complete price, 4 open questions, 3 planted model mistakes caught. |

## How I work

- I start from your file, script or URL and an example of the correct result.
- Your original is never changed. You get a new file, a fixed script or a report.
- Nothing is guessed. Rows or cases that need a decision are listed for you.
- Every fix comes with a test that reproduces the bug and proves the fix.
- No access to live servers, passwords or production accounts is needed.

## Run a sample

You need Python 3.11 or newer. On Windows PowerShell:

```powershell
cd 02-data-cleanup-expenses
py -m pip install -r requirements.txt
py -m pytest -q
```

On macOS or Linux, use `python3` instead of `py`. Each sample's README has
its own demo command.

## German summary

A short German summary is in [README.de.md](README.de.md).

---
Self-directed samples on synthetic data, not client work.

AI disclosure: I work with AI coding tools, which do most of the implementation and drafting. Every result is tested before delivery, and I remain accountable for it.
