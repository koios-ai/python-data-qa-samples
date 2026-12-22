# Running the sync every morning

`sync.py` is safe to run on a schedule: each run fetches only what changed since the
last run, never adds a duplicate row, and leaves the workbook untouched when it fails.
It exits with `0` on success, `1` when the sync failed and `2` when the config or
token is wrong, so the scheduler can show a failed run.

The examples assume the sample lives in `C:\ticket-sync` (Windows) or
`/opt/ticket-sync` (Linux/macOS), with a virtual environment in `.venv` and your own
`config.toml` copied from `config.example.toml`.

## Windows: Task Scheduler

1. Store the token once as a user environment variable (placeholder shown, use your own):

   ```powershell
   setx TICKETS_API_TOKEN "<your-api-token>"
   ```

   `setx` affects new processes only, so open a new terminal afterwards. Task Scheduler
   may not see the new variable until you log off and on again (or restart), so do that
   before the first scheduled run. The value is stored in your Windows user profile,
   not in the project folder.

2. Create `C:\ticket-sync\run_sync.cmd` so the task has one simple command and a log file:

   ```bat
   @echo off
   cd /d C:\ticket-sync
   if not exist logs mkdir logs
   .venv\Scripts\python.exe sync.py --config config.toml >> logs\sync.log 2>&1
   exit /b %ERRORLEVEL%
   ```

3. Register a daily task at 07:00 for the current user:

   ```powershell
   schtasks /Create /TN "TicketSync" /TR "C:\ticket-sync\run_sync.cmd" /SC DAILY /ST 07:00 /F
   ```

4. Test it now and check the result:

   ```powershell
   schtasks /Run /TN "TicketSync"
   schtasks /Query /TN "TicketSync" /V /FO LIST   # "Last Result: 0" means success
   Get-Content C:\ticket-sync\logs\sync.log -Tail 20
   ```

To remove the task: `schtasks /Delete /TN "TicketSync" /F`.

Notes:

- By default the task runs only while you are logged on. "Run whether user is logged
  on or not" needs the account password (`/RU` and `/RP`); decide that with whoever
  owns the machine.
- Task Scheduler does not start a second copy while one is still running (default
  setting "Do not start a new instance"), so runs never overlap.
- If the workbook is open in Excel at 07:00, the run stops with
  `Is it open in Excel?` and exit code 1. Nothing is lost: the next run picks up the
  same changes.

## Linux and macOS: cron

1. Put the token in a file only you can read:

   ```bash
   printf 'export TICKETS_API_TOKEN="<your-api-token>"\n' > /opt/ticket-sync/.env
   chmod 600 /opt/ticket-sync/.env
   mkdir -p /opt/ticket-sync/logs
   ```

2. Add one line with `crontab -e` (runs daily at 07:00 machine time):

   ```cron
   0 7 * * * cd /opt/ticket-sync && . ./.env && flock -n /tmp/ticket-sync.lock .venv/bin/python sync.py --config config.toml >> logs/sync.log 2>&1
   ```

   `flock -n` skips a run if the previous one is still busy. macOS has no `flock` by
   default: drop it there, or install it with Homebrew (`brew install flock`).

   New workbook and state files are readable only by the account that runs the sync. To
   share the workbook, set its permissions once, for example `chmod 640 tickets.xlsx`.
   Later runs keep them.

3. Check it:

   ```bash
   crontab -l
   tail -n 20 /opt/ticket-sync/logs/sync.log
   ```

To get an email when a run fails, set `MAILTO=you@example.com` at the top of the
crontab (needs a working local mail setup) or append `|| <your alert command>` to the line.

## After a long break, a lost state file or a moved workbook

Delete nothing. Run once with `--full`: every ticket is fetched again, existing rows are
updated in place, and no duplicates are added.

If the workbook was moved or deleted but `sync_state.json` is still there, the script
notices it, logs `tickets.xlsx not found; ignoring saved state, doing a full sync`, and
rebuilds the workbook from all tickets. It does not write a near-empty workbook with
only the latest changes. If you moved the workbook on purpose, update `workbook` in
`config.toml` first.

A `--full` run once a week also picks up any ticket the API saved late with an older
`updated_at` (see Limits in `README.md`).

```bash
python sync.py --config config.toml --full
```
