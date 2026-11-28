# Fix notes: order export stopped after 100 orders

## Symptom

The nightly export wrote a CSV with exactly 100 orders. The API held 250
orders for the same period. The script printed `exported 100 orders` and
exited with code 0, so nothing looked wrong.

## Root cause

The original loop in `before/export_orders.py` decided "this is the last page"
from the page length:

```python
page = transport(cursor, page_size)  # asks for 500 rows
orders.extend(page["orders"])
# Fewer rows than we asked for means this was the last page.
if len(page["orders"]) < page_size:
    break
```

The script asks for 500 rows per page. The API returns at most 100 rows per
page and does not report an error for the larger request. So the first page
always had 100 rows, 100 is less than 500, and the loop stopped. The
`next_cursor` the API sent with that page was never used.

A short page is not a last page. Cursor APIs may return fewer rows than
requested on any page (size caps, filtered rows, time limits on the server).
Only `next_cursor: null` means "no more pages".

## The fix

`after/export_orders.py` ends the loop on the cursor alone. Page length is no
longer used. The core of the change:

```python
for _ in range(max_pages):
    page = _fetch_page(transport, cursor, page_size, retries, sleep)
    batch, next_cursor = _check_page(page)
    ...
    orders.extend(batch)
    if next_cursor is None:
        return orders
    if next_cursor in seen_cursors:
        raise ExportError(...)
    seen_cursors.add(next_cursor)
    cursor = next_cursor
raise ExportError(...)
```

The full change is in `fix.diff`.

Following the cursor to the end removes a safety stop the old length check
gave by accident. These safeguards replace it:

- **Malformed page**: a page without an `orders` list, without a
  `next_cursor` field, with a blank or non-string cursor, or with an order
  that lacks a CSV column raises `ExportError`.
- **Cursor loop**: a cursor the API already sent raises `ExportError`
  instead of looping forever.
- **Page budget**: after `--max-pages` pages (default 1000) without reaching
  the end, the run raises `ExportError`. It does not return the rows so far.
- **Duplicate orders**: an `order_id` seen twice raises `ExportError`, so a
  shifting cursor cannot produce a CSV with double rows.

One small hardening change was added on top of the fix:

- **Retry**: HTTP 429, 500, 502, 503 and 504 answers and connect or read
  timeouts are retried twice, after 0.5 s and 1 s, for the same page. Other
  errors (for example HTTP 401 or a refused connection) fail at once. Invalid
  JSON from the API raises `ExportError`.
- **Safe write**: the CSV is written to a temporary file in the same folder
  and swapped in with `os.replace` only when it is complete.

## Why it is safe

- Same command line, same CSV columns and order, same row order. Nothing
  downstream needs to change. `--max-pages` is a new optional flag.
- The CSV is written only after every page has arrived and passed the checks.
  On any error, including a write that fails halfway, a locked output file or
  a missing output folder, the script prints `export failed, no CSV written:
  ...` and exits with code 1. No partial CSV is left behind and an existing
  CSV stays as it was. A failed run can no longer look like a smaller, valid
  export.
- Every new error stops the run loudly. None of them drops rows silently.
- Standard library only. No new dependency.

## Regression test

The same scenario runs against both versions: the fake API in `fake_api.py`
with the 250 orders from `fixtures/orders.json`, page size capped at 100.

| Test | Version | Result |
|---|---|---|
| `test_original_script_drops_150_of_250_orders` | `before/` | Pins the bug: 100 rows, 1 API request, `ORD-10101` to `ORD-10250` missing |
| `test_fixed_script_exports_all_250_orders` | `after/` | All 250 orders, unchanged and in API order, 3 API requests |

Pointed at `before/`, the regression test `test_fixed_script_exports_all_250_orders`
fails, because the original returns 100 orders instead of 250. On `after/`
it passes. `test_short_page_in_the_middle_is_not_the_end` shows the same bug
when a short page comes later, not first: the original stops after 3 of 5
orders, the fix returns all 5.

Run them with:

```bash
python -m pytest -q -k "drops_150 or all_250 or short_page"
```
