# Fix notes: `monthly_totals.py` and CSV files from German/European Excel

The script reads an expense export (`date`, `category`, `amount`) and prints
totals per month and category. It worked on the developer's US test file
(`fixtures/00_us_baseline.csv`). Files saved by other Excel setups crashed it
or, worse, gave wrong totals without any warning.

The original is kept unchanged in `before/monthly_totals.py`. The fix is in
`after/monthly_totals.py`. The output format (screen and `--out` CSV) is
unchanged, so anything that reads the totals file keeps working. This is
checked by `test_after_output_format_unchanged_on_us_baseline`.

## Summary

| # | Symptom | Root cause | Fix | Regression tests |
|---|---|---|---|---|
| 1 | `KeyError: 'date'` on a file saved as Excel "CSV UTF-8" | UTF-8 byte order mark (BOM) | Decode with `utf-8-sig`; strip a stray BOM from header names | `test_before_bom_crashes_with_keyerror_date`, `test_after_bom_is_removed_from_header` |
| 2 | `UnicodeDecodeError ... byte 0xfc` on German Excel "CSV (Trennzeichen-getrennt)" | File is Windows-1252, not UTF-8 | Try UTF-8 first, fall back to Windows-1252, `--encoding` override | `test_before_cp1252_crashes_with_unicode_decode_error`, `test_after_cp1252_fallback_keeps_umlauts`, `test_explicit_encoding_override` |
| 3 | `KeyError: 'amount'` on semicolon files | Delimiter hard-wired to `,`, so the whole row is one column | `csv.Sniffer` limited to `, ; TAB`, checked against the header, `--delimiter` override | `test_before_semicolon_puts_whole_row_in_one_column`, `test_after_semicolon_delimiter_detected`, `test_quoted_field_containing_semicolons` |
| 4 | **No error, but the total is too low** | `float("89,90")` fails and a `try/except: continue` drops the row | Explicit decimal rule, `Decimal` for money, bad rows reported, exit code 1 | `test_before_decimal_comma_silently_under_reports`, `test_after_decimal_comma_counts_every_row` |
| 5 | April spending shows up in March, and a month `2026-28` appears | `03.04.2026` read as month 3, day 4 | Dates with dots are day-first (German rule); invalid dates rejected | `test_before_german_dates_go_to_wrong_months`, `test_after_german_dates_are_day_first` |
| 6 | `1.500` (meant: 1,500 EUR) counted as 1.50 EUR; `n/a` rows vanish | Same `float()` and `try/except` | `--decimal auto` refuses `1.500` and names the line | `test_before_reads_thousands_dot_as_decimal_and_drops_na`, `test_after_refuses_ambiguous_and_reports_line_numbers` |

## 1. UTF-8 BOM: `KeyError: 'date'`

**Symptom.** The file opens fine in Excel. The script stops at once with
`KeyError: 'date'`, although the header clearly says `date`.

**Root cause.** Excel's "CSV UTF-8 (Comma delimited)" format writes three
invisible bytes (`EF BB BF`, the byte order mark) at the start of the file.
Opening the file with `encoding="utf-8"` keeps them as the character U+FEFF,
so the first column is called `"﻿date"`, not `"date"`.

**Fix.** Decode with `utf-8-sig`, which removes the BOM if it is there and
does nothing if it is not. Header names are also stripped of a stray BOM and
spaces and compared in lower case, so `--encoding utf-8` or a header like
`Date` still work.

## 2. Windows-1252: `UnicodeDecodeError`

**Symptom.** `UnicodeDecodeError: 'utf-8' codec can't decode byte 0xfc in
position 57`. Byte 57 is the `ü` of `Bürobedarf`.

**Root cause.** German Excel's default "CSV (Trennzeichen-getrennt)" format
saves in the Windows code page (Windows-1252), where `ü` is the single byte
`0xFC`. That byte is not valid UTF-8.

**Fix.** Read the file as bytes and try UTF-8 first. UTF-8 is strict, so a
real Windows-1252 file with umlauts fails cleanly and the script falls back to
Windows-1252. The chosen encoding is printed in the summary line. If neither
works, or a file uses another code page, `--encoding` sets it explicitly. An
explicit encoding that cannot decode the file is an error (exit code 2).

## 3. Semicolon delimiter: whole row in one column

**Symptom.** `KeyError: 'amount'`.

**Root cause.** In German, Austrian and Swiss Windows settings the list
separator is `;`, because `,` is the decimal mark. With the comma delimiter
hard-wired, the header becomes one column named `date;category;amount`.

**Fix.** `csv.Sniffer` suggests a delimiter, limited to `,`, `;` and TAB.
Sniffer can be fooled by decimal commas, so its guess is only accepted if the
header then contains `date`, `category` and `amount`; otherwise the other two
candidates are tried. If none fits, the script stops with exit code 2 and
shows the header. `--delimiter comma|semicolon|tab` overrides detection.
Quoted fields that contain `;` are handled by the `csv` module as usual.

## 4. Decimal comma: the silent wrong total

This is the dangerous one, because nothing looks wrong.

**Symptom.** `fixtures/04_decimal_comma.csv` has 10 expenses. The original
script prints `TOTAL 2613.00` with exit code 0 and no message. The correct
total is `5790.25`. It under-reports by **3177.25 EUR**, and the printed
report still looks complete.

**Root cause.** Amounts are written the German way: `89,90`, `2.480,00`.
`float("89,90")` raises `ValueError`, and the original code catches it:

```python
try:
    amount = float(row["amount"])
except ValueError:
    continue  # skip blank or junk lines
```

The `except` was meant for empty lines. It also hides every amount with
cents: 5 of the 10 rows are dropped. Only whole numbers like `1250` survive.

**Fix.**
- `parse_amount` applies an explicit rule: `--decimal comma` (`1.234,56`),
  `--decimal dot` (`1,234.56`) or `--decimal auto` (default).
- `auto` decides per value only when the value itself proves it:
  `1.234,56` (both marks: the last one is decimal), `89,90` (one mark, not
  three digits after it), `1.234.567` (repeated mark is a thousands separator).
- Thousands groups must have exactly three digits. A value that does not fit
  the chosen rule is rejected, never re-read another way.
- Amounts become `Decimal`, not `float`, so cents add up exactly. Totals are
  rounded half-up to cents only for output (`0.005` shows as `0.01`).
- No row is skipped silently. Each rejected row is printed with its line
  number and reason, the report says `INCOMPLETE`, the exit code is 1, and
  the `--out` file is not written (an older file at that path is removed), so
  incomplete totals cannot be passed on by accident. A successful run writes
  to a temporary file first and then renames it into place. Truly empty lines and Excel's `;;` filler rows are not data; they
  are counted in the summary line.

## 5. German dates: wrong month

**Symptom.** `fixtures/05_german_dates.csv`: the grand total `2951.30` is
right, but April shows `1250.00` instead of `1701.30`, and the report lists the
months `2026-03`, `2026-07`, `2026-11` and `2026-28`.

**Root cause.** The original date parser was written for Excel's US format
`4/3/2026` (month first) and "also accepts" dots. `03.04.2026` means 3 April
in Germany, but the code reads it as month 3. `28.04.2026` becomes month 28,
which the code never checks.

**Fix.** The separator decides the rule: `2026-04-03` is ISO, `03.04.2026`
is day-first (German convention), `4/3/2026` is month-first (US Excel).
`datetime.strptime` validates the date, so `28.13.2026` is rejected with its
line number instead of creating a month 13.

## 6. Ambiguous `1.500` and junk values

**Symptom.** `fixtures/06_ambiguous_and_bad_rows.csv`: the original prints
`TOTAL 1251.50` with exit code 0. The laptop for `1.500` (meant: 1,500 EUR) is
counted as 1.50 EUR, and the `n/a` row disappears.

**Root cause.** `1.500` is a valid `float`. It can mean 1500 (German
thousands dot) or 1.5 (US decimal point); the file alone cannot tell.

**Fix.** `--decimal auto` refuses to guess: line 3 is rejected with
`ambiguous amount '1.500': pass --decimal comma or --decimal dot`. Line 4
(`n/a`) is rejected as not an amount. The exit code is 1. With
`--decimal comma` the laptop counts as `1500.00` and only line 4 remains,
which needs a person to correct the data.

## How to run the checks

```bash
python -m pytest -q
ruff check .
ruff format --check .
python demo.py my_run   # same output as the committed sample_output/
```
