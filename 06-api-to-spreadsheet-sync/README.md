# Daily API-to-Excel sync: 120 tickets on day 1, then 8 new and 3 changed on day 2, with 0 duplicate rows and 1 rate limit retried automatically

## The brief

"Our helpdesk has a REST API. Every morning someone copies yesterday's tickets into the
team's Excel file by hand, and rows get duplicated or missed. We want a script that runs
on its own each morning, adds only new tickets, updates tickets whose status changed,
and keeps a small per-day summary sheet. The API token must not sit in a config file."

## What was delivered

- One script that fills the team's Excel file every morning without anyone touching it.
- New tickets are added at the bottom. Tickets that changed are updated in their own row.
  Running it twice never creates a duplicate.
- A second sheet counts each day's tickets by status and priority.
- It copes with a slow or busy API, stops with a clear message when something is wrong,
  and never leaves a half-written workbook behind. The API token stays out of the files.

### Technical details

- `sync.py`: the command-line script, `python sync.py --config config.toml [--full]`.
  Standard library plus `openpyxl`. Exit code `0` success, `1` sync failed, `2` config
  or token problem.
- Config (`config.example.toml`, TOML): base URL, page size, timeout, retry limits,
  workbook path, and the **name** of the environment variable that holds the token. The
  script refuses a config with keys such as `token`, `api_key`, `password` or `secret`,
  a token pasted into `token_env`, the token value anywhere in the file, or a plain
  `http://` URL to anything other than localhost.
- Paging: follows `next_page` to the last page; the same ID on two pages is written once.
- Retries: HTTP 429, 500, 502, 503, 504 and network errors, with backoff of 1 s, 2 s,
  4 s, 8 s. `Retry-After` is honoured up to `max_wait_seconds`. A wrong token (401/403)
  fails at once. The token is never sent on to a redirect target.
- Incremental sync: `sync_state.json` keeps the newest `updated_at` seen and the IDs at
  exactly that time, so the next run asks only for changes. If the workbook is missing,
  the saved state is ignored and everything is fetched again.
- Safe writes: workbook and state go to a temp file that is then swapped in. If Excel
  has the file open, the run stops with a clear message and changes nothing. Other
  sheets and notes columns to the right of the data are kept.
- Workbook: sheet `tickets` (bold header, frozen first row, filter, real Excel dates in
  UTC) and sheet `daily_summary` (tickets per created day by status and priority;
  unknown statuses get their own column).
- `fake_api.py`: a small fake ticket API on `127.0.0.1` (or in-process for the tests),
  with simulated rate limits and outages, so everything runs without internet.
- `demo.py`: three syncs against the fake API; output committed in `sample_output/`.
- `SCHEDULING.md`: daily runs with Windows Task Scheduler (`schtasks`) and cron.
- `fixtures/`: 120 synthetic tickets for day 1, plus 8 new and 3 changed for day 2.

## Results

From `python demo.py sample_output` (see `sample_output/run_log.txt`):

```
run 1: 120 new, 0 updated, 0 unchanged, 0 duplicates | retries: 1 after HTTP 429 | pages: 3, records fetched: 120 | rows in workbook: 120
run 2: 8 new, 3 updated, 1 unchanged, 0 duplicates | retries: none | pages: 1, records fetched: 12 | rows in workbook: 128
run 3: 0 new, 0 updated, 1 unchanged, 0 duplicates | retries: none | pages: 1, records fetched: 1 | rows in workbook: 128
```

- Run 1 read 120 tickets in 3 pages of 50. The fake API answered page 2 with HTTP 429
  and `Retry-After: 1`; the script waited 1 second and continued.
- Run 2 asked only for changes and got 12 records in 1 page: 8 new tickets were
  appended, 3 changed tickets (IDs 1005, 1043, 1078) were updated in their existing
  rows, and 1 record that the API sent again was skipped. The workbook has 128 rows and
  128 unique IDs.
- Run 3 found nothing new and left `tickets.xlsx` untouched.
- `daily_summary` has 6 days: 24 tickets on each day from 2026-11-02 to 2026-11-06,
  and 8 on 2026-11-07.

`tests/test_demo.py` repeats the demo and asserts each of these numbers, and checks
that the committed `sample_output/run_log.txt` and the lines above match a fresh run.

## Run it yourself

Start at the root of the cloned repository. Python 3.11 or newer.

Windows PowerShell, window 1 (the fake API, leave it running):

```powershell
cd 06-api-to-spreadsheet-sync
py -m pip install -r requirements.txt
py fake_api.py --port 8765
```

Windows PowerShell, window 2 (the sync, the demo and the tests):

```powershell
cd 06-api-to-spreadsheet-sync
$env:TICKETS_API_TOKEN = "local-demo-token"   # the fake API's demo token
py sync.py --config config.example.toml       # writes output\tickets.xlsx
py demo.py my_run                             # three syncs, writes my_run\run_log.txt
py -m pytest -q
```

Close window 1 (or press Ctrl+C there) when you are done.

macOS / Linux:

```bash
cd 06-api-to-spreadsheet-sync
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python demo.py my_run               # starts and stops its own fake API
.venv/bin/python -m pytest -q

# By hand: start the fake API in the background, sync once, stop the API again
.venv/bin/python fake_api.py --port 8765 & API_PID=$!
sleep 1
TICKETS_API_TOKEN="local-demo-token" .venv/bin/python sync.py --config config.example.toml
kill "$API_PID"
```

For a real API, copy `config.example.toml` to `config.toml`, set an `https://`
`base_url`, and put your token only in the environment, never in the file:

```powershell
$env:TICKETS_API_TOKEN = "<your-api-token>"      # PowerShell
```

```bash
export TICKETS_API_TOKEN="<your-api-token>"      # macOS / Linux
```

Daily scheduling is described in `SCHEDULING.md`.

## How it was verified

```bash
python -m pytest -q      # 61 passed
ruff check .
ruff format --check .
```

The tests cover pagination, retry and backoff (with a fake sleep, so no test really
waits), the `Retry-After` cap, idempotent re-runs, a lost state file, a missing
workbook, updates in place, the state file contents, atomic writes during a simulated
crash, a workbook locked by Excel, file permissions, configs with inline tokens or plain
`http://` URLs, the token not following redirects, exit codes, the workbook format, and
runs over real HTTP on `127.0.0.1` through `urllib`.

## Limits

- Built for one common API shape: `GET /tickets?updated_since=...&page=N&per_page=M`
  returning `{"data": [...], "next_page": N+1 or null}`. Cursor tokens or `Link`
  headers need a small change in `fetch_changes`.
- An `updated_at` cursor trusts the API's clock and ordering. A ticket that the API
  saves late with an older `updated_at` than the last run's cursor is missed until it
  changes again or a `--full` run picks it up. A weekly `--full` run closes that gap.
- Timestamps without a time zone are treated as UTC. Times are stored in UTC, because
  Excel cells have no time zone.
- Tickets deleted in the source system stay in the workbook.
- `Retry-After` is read as seconds; the rarer date form falls back to normal backoff.
- The column list is fixed in `sync.py`. If someone inserts or renames a column in the
  `tickets` sheet, the sync stops with a clear error instead of writing into the wrong
  columns. Extra columns to the right of column H are not checked.
- `openpyxl` does not keep charts, images or pivot tables in the workbook it rewrites.
  Keep those in a separate report file that reads from this one.
- Tested against the fake API only, not against a specific vendor's API.

## Kurzfassung (Deutsch)

Das Skript holt jeden Morgen neue und geänderte Tickets aus einer REST-JSON-API und
schreibt sie ohne Duplikate in eine Excel-Arbeitsmappe, inklusive Tagesübersicht nach
Status und Priorität. Es blättert durch alle Seiten, wiederholt Anfragen bei HTTP 429
und 5xx mit Wartezeit, und es speichert die Mappe atomar, damit ein Absturz keine Datei
beschädigt. Im Demo-Lauf kamen am ersten Tag 120 Tickets, am zweiten 8 neue und 3
geänderte Tickets hinzu, mit 0 doppelten Zeilen. Der API-Token steht nie in der
Konfigurationsdatei, sondern nur in einer Umgebungsvariable. Die Einrichtung als
täglicher Task unter Windows und per cron steht in `SCHEDULING.md`.

---
Self-directed sample on synthetic data, not client work.

AI disclosure: I work with AI coding tools, which do most of the implementation and drafting. Every result is tested before delivery, and I remain accountable for it.
