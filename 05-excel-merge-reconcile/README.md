# Orders, payments and CRM in one workbook: 200 orders and 210 payment rows reconciled by fixed rules, 9 exceptions for a person to decide

## The brief

"We run a small online shop. Every month we export orders from the shop system, payments from
our payment provider and customers from the CRM. The order numbers never look the same in two
systems, the CRM has duplicates, and some customers pay in parts. We want one workbook that
says which orders are paid, unpaid, underpaid, overpaid or refunded, lists payments we cannot
place, and shows clean customer data on each order. Next month we want to do it again ourselves."

## What was delivered

- `reconcile.py`: one command that reads the three exports and writes the results to a new
  folder. Order numbers such as `#1042`, `1042`, `SO-1042`, `Order 1042` and `so-01042` are the
  same order. E-mails are compared without spaces and case. Nothing is matched by similarity:
  a row that no rule covers goes to `exceptions` with a reason and a suggested next step.
- A config section at the top of the script: order-number pattern, amount tolerance in cents
  (default 0), currency, accepted date formats, CSV delimiter, column names per export, and the
  list of statuses.
- `sample_output/reconciliation.xlsx` with five sheets:
  `summary` (count and EUR totals per status, plus a check that every input ID appears in the output),
  `orders_reconciled` (one row per order with clean customer data and payment details),
  `exceptions`, `customer_duplicates`, and `rules` (the matching rules in plain English).
  Bold header, frozen first row, filters, column widths, amounts stored as numbers.
- `sample_output/REPORT.md`: a short summary note, written by the same command.
- `HOW_TO_RERUN.md`: step-by-step Windows PowerShell instructions for next month's files.
- `make_sample_data.py`: a seeded generator for the synthetic inputs in `data/`.
- `tests/test_reconcile.py`: tests for each rule, each status and every number in this README.

## Results

From the committed run on the synthetic exports in `data/` (output in `sample_output/`):

- Input: 200 order rows, 210 payment rows and 150 CRM rows.
- Orders: 187 paid, 8 unpaid, 3 underpaid, 1 overpaid, 1 refunded.
- Payments: 206 payment rows linked to an order, 4 not linked. Of those, 2 point to order
  numbers that do not exist, 1 carries an invoice number instead of an order number, and
  1 is a repeated export row (same transaction ID twice).
- Exceptions: 9 exceptions for a person to decide: the 4 payments above, 3 underpaid
  orders, 1 overpaid order (paid twice) and 1 order whose customer e-mail is not in the CRM.
  One underpaid order, SO-1131, is EUR 0.03 short. With the default tolerance of 0 cents it
  is reported, not hidden. Running with `--tolerance-cents 5` gives 188 paid and
  8 exceptions.
- Customers: the 150 CRM rows are 143 customers; 6 customers had more than one record
  (13 rows), listed in `customer_duplicates`.
- Money, exact to the cent: order totals EUR 25,244.00; linked payments EUR 23,759.20;
  payments not linked EUR 294.90; all payment rows together EUR 24,054.10.
- Output check: the order IDs and transaction IDs written to the workbook are counted again
  and match the input files exactly: OK. The tests repeat this check against the raw input files.

## Run it yourself

From the repository root after cloning. Windows PowerShell:

```powershell
cd 05-excel-merge-reconcile
py -3 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
python reconcile.py --orders data\orders.xlsx --payments data\payments.csv --customers data\customers.xlsx --out my_output
```

macOS / Linux:

```bash
cd 05-excel-merge-reconcile
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python reconcile.py --orders data/orders.xlsx --payments data/payments.csv \
  --customers data/customers.xlsx --out my_output
```

The command prints the summary note and writes `my_output/reconciliation.xlsx` and
`my_output/REPORT.md`. The input files are only read. To rebuild the synthetic inputs:
`python make_sample_data.py`.

## How it was verified

```bash
python -m pytest -q
ruff check .
ruff format --check .
```

Result: `74 passed`. The tests cover order-number and e-mail cleaning, every status
(paid with one or two payments, unpaid, underpaid, overpaid, refunded, the tolerance setting),
each reason a payment or order is not linked, CRM duplicate merging, the
output ID check (including that it fails on a missing or doubled ID), formula-like text stored
as text, a clear stop for a wrong CSV encoding or a workbook left open in Excel, unchanged input files (SHA-256 before and after), exact cent totals
against an independent sum of the input files, that the committed `sample_output/` matches a
fresh run, that the generator reproduces `data/`, and every number in this README.

## Limits

- Payments are linked by order reference only. A payment without a usable reference is listed
  as an exception; the script does not guess the order from the amount, date or name.
- Customers are linked by exact cleaned e-mail. Two CRM records for one person with different
  e-mails stay two customers.
- One currency (EUR) per run. Other currencies are listed as exceptions, not converted.
- Reads the first sheet of each `.xlsx` file, or a `.csv` file. Changed column names are set in
  the config section; a missing column stops the run with a clear message.
- Dates written as text are read day first (`05/10/2026` is 5 October). A US export
  (month first) would be misread; set `date_formats` in the config for such a file.
- Amounts with thousands separators such as `1.234,56` or `1,234.56` are not parsed; those rows
  go to `exceptions` as "amount not readable".
- Payment rows of a type other than `payment` or `refund` (chargebacks, fees, payouts) are not
  counted; they are listed as exceptions.
- The workbook is a new file each run. It does not update an existing workbook, the shop, the
  payment provider or the CRM.

## Kurzfassung (Deutsch)

Das Skript führt drei Monatsexporte (Shop-Bestellungen, Zahlungen, CRM-Kunden) nach festen
Regeln zu einer Excel-Arbeitsmappe zusammen. Im Beispiel wurden 200 Bestellungen und 210
Zahlungszeilen abgeglichen; 9 Ausnahmen bleiben zur Entscheidung durch eine Person. Bestellnummern
in verschiedenen Schreibweisen werden vereinheitlicht, doppelte CRM-Einträge zusammengeführt,
und nichts wird geschätzt: Was keine Regel abdeckt, steht mit Begründung im Blatt
`exceptions`. Alle Beträge sind centgenau, und jede Bestell- und Transaktionsnummer erscheint im Ergebnis
genau so oft wie in den Eingabedateien. Nächsten
Monat genügt derselbe Befehl mit den neuen Dateien.

---
Self-directed sample on synthetic data, not client work.

AI disclosure: I work with AI coding tools, which do most of the implementation and drafting. Every result is tested before delivery, and I remain accountable for it.
