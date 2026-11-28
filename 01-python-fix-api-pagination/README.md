# Order export fixed: all 250 orders in the CSV instead of 100

## The brief

> Our nightly Python script pulls orders from our shop API and writes a CSV
> for accounting. It ran fine for months. Since the API provider's last
> update, the CSV always has exactly 100 rows, but the shop shows 250 orders.
> There is no error and no warning. Please fix it, prove it with tests, and
> explain what went wrong.

## What was delivered

- `after/export_orders.py`: the fixed script. Standard library only, same
  command line, same CSV columns.
- `before/export_orders.py`: the original script, unchanged, so the bug can
  be reproduced.
- `fix.diff`: the change as a unified diff.
- `FIX_NOTES.md`: symptom, root cause, fix, why it is safe, regression test.
- `tests/test_export_orders.py`: pytest suite with the regression test and
  edge cases.
- `fake_api.py` and `fixtures/orders.json`: an offline fake of the orders API
  with 250 synthetic orders. Like the real API after its update, it returns
  at most 100 orders per page.
- `demo.py` and `sample_output/`: both versions run side by side on the
  fixture. The output is committed.

The fixed script:

- follows `next_cursor` until the API reports no next page. A short or empty
  page no longer ends the export;
- rejects malformed pages, repeated cursors and duplicate order IDs with a
  clear error;
- stops with an error after `--max-pages` pages (default 1000) instead of
  looping or returning part of the data;
- retries HTTP 429, 500, 502, 503 and 504 answers and connect or read
  timeouts twice, after 0.5 s and 1 s. Other errors, such as a refused
  connection or HTTP 401, fail at once;
- writes the CSV only after every page has arrived, through a temporary file
  in the same folder. On any error, including a missing output folder or an
  output file locked by another program, it exits with code 1, writes no
  partial CSV and leaves an existing CSV as it was.

## Results

From `python demo.py <new folder>`. The committed copy of that output is in
`sample_output/`:

| | Orders | Order value | API requests |
|---|---:|---:|---:|
| In the fake API | 250 | EUR 31,811.38 | |
| Original script CSV | 100 | EUR 12,863.93 | 1 |
| Fixed script CSV | 250 | EUR 31,811.38 | 3 |
| Missing from the original CSV | 150 | EUR 18,947.45 | |

The API holds 250 orders. The original script exported 100 and stopped after
1 API request. The fixed script exports all 250 in 3 API requests. The 150
orders the old CSV dropped without a warning (ORD-10101 to ORD-10250) are
worth EUR 18,947.45 of EUR 31,811.38. The old CSV showed EUR 12,863.93.

With one simulated HTTP 503 on the second request, the fixed script retried
and still exported all 250 orders in 4 requests.

## Run it yourself

Start in the repository root after cloning.

Windows PowerShell:

```powershell
cd 01-python-fix-api-pagination
py -m pip install -r requirements.txt
py -m pytest -q
py demo.py my_run
```

macOS / Linux:

```bash
cd 01-python-fix-api-pagination
python3 -m pip install -r requirements.txt
python3 -m pytest -q
python3 demo.py my_run
```

`demo.py` needs a new or empty output directory and never overwrites files.
Against a real API, the fixed script runs as
`python after/export_orders.py --base-url http://127.0.0.1:8000 --out orders.csv`.

## How it was verified

`python -m pytest -q` from this folder: **48 passed**, offline, in a few
seconds. `ruff check .` and `ruff format --check .` pass.

- The same scenario runs against both versions. The original returns 100 of
  250 orders and the test checks exactly which 150 are missing. The fixed
  version returns all 250, unchanged and in API order.
- Edge cases: short page in the middle, empty page in the middle, no orders
  at all, repeated cursor, page budget, duplicate order, 8 kinds of malformed
  page, invalid settings, retry with backoff, connect and read timeouts,
  retries used up, errors that must not be retried, a write that fails
  halfway, a locked output file, a missing output folder.
- The HTTP transport and the command line run against a local test server on
  127.0.0.1, including an HTTP 503 and an invalid JSON answer.
- One test reruns the demo and compares it with the committed
  `sample_output/`. Another checks that the numbers in the Results section
  are the ones the demo produces.

## Limits

- Synthetic data and an offline fake API. The HTTP code is tested only
  against a local server, not a real shop API.
- No authentication. A real API usually needs a token header; how it is
  supplied depends on the client's setup.
- The export is held in memory before writing. That is fine for tens of
  thousands of orders, not for millions.
- If orders change while the export runs and the API repeats an order, the
  run stops with an error. It does not try to merge the data.
- The retry policy is fixed (2 retries, 0.5 s and 1 s). It does not read a
  `Retry-After` header.
- This is not a scheduler, a general API client or a data validation tool.

## Kurzfassung (Deutsch)

Ein Exportskript holte Bestellungen aus einer API mit Cursor-Paginierung und
schrieb ohne Fehlermeldung nur 100 von 250 Bestellungen in die CSV-Datei.
Ursache: Das Skript hielt eine kurze Seite für die letzte Seite, die API
liefert seit einem Update aber höchstens 100 Zeilen pro Seite. Die Korrektur
folgt dem `next_cursor` bis zum Ende, lehnt fehlerhafte Antworten ab, erkennt
Cursor-Schleifen und wiederholt vorübergehende Fehler. 48 Tests laufen offline
gegen eine simulierte API, darunter ein Regressionstest, der den Fehler mit
der Originalversion nachstellt. Alle Daten sind synthetisch.

---
Self-directed sample on synthetic data, not client work.

AI disclosure: I work with AI coding tools, which do most of the implementation and drafting. Every result is tested before delivery, and I remain accountable for it.
