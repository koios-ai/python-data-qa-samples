# How to re-run next month (Windows PowerShell)

You need Python 3.11 or newer. Check with `py -3 --version`.

## One-time setup

```powershell
cd C:\path\to\05-excel-merge-reconcile
py -3 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
```

If PowerShell refuses to run `Activate.ps1`, run this once and try again:
`Set-ExecutionPolicy -Scope CurrentUser RemoteSigned`.

## Every month

1. Export the three files as usual and put them in a new folder, for example
   `C:\exports\2026-11\`: `orders.xlsx`, `payments.csv`, `customers.xlsx`.
2. Open PowerShell and run:

   ```powershell
   cd C:\path\to\05-excel-merge-reconcile
   .\.venv\Scripts\Activate.ps1
   python reconcile.py `
     --orders C:\exports\2026-11\orders.xlsx `
     --payments C:\exports\2026-11\payments.csv `
     --customers C:\exports\2026-11\customers.xlsx `
     --out C:\exports\2026-11\result
   ```

3. Open `C:\exports\2026-11\result\reconciliation.xlsx`. Start with the `summary` sheet:
   both "check: ... as in the input" rows must say `OK`. Then work through `exceptions`.
   `REPORT.md` in the same folder is the short written summary.

The export files are only read, never changed. The `--out` folder must be different from the
folder that holds the exports; files already in it with the same names are replaced. If
`reconciliation.xlsx` from an earlier run is still open in Excel, the run stops with
"Close the workbook and run again".

## Options

- Accept small rounding gaps as paid, for example up to 5 cents: add `--tolerance-cents 5`.
  The default is 0, so every cent of difference is reported.

## When an export changes

Open `reconcile.py` and edit the `CONFIG` block at the top. Nothing else needs to change.

- A column was renamed: change the header text under `orders_columns`, `payments_columns` or
  `customers_columns`. If a column is missing, the run stops and names the missing column.
- The payment file uses `;` between values: set `"csv_delimiter": ";"`.
- The run stops with "cannot be read as utf-8-sig": the CSV comes from older Windows software.
  Set `"csv_encoding": "cp1252"`.
- The provider adds a new row type (for example `chargeback`): such rows are listed in
  `exceptions` and not counted. Add the type to `payment_types` only once you know how it
  should count (`1` = money received, `-1` = money returned).
- A new date format appears (it is listed as "date not recognised" in `exceptions`): add it to
  `date_formats`, for example `"%d-%m-%Y"`.
- A new order-number prefix appears (payments land in `exceptions` with "is not an order
  number"): extend `id_pattern`, or ask me to.

After any change, run the tests once: `python -m pip install pytest==9.1.1` (if needed), then
`python -m pytest -q`.
