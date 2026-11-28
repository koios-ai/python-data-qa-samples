# Web QA sample: 10 browser checks on a demo shop, 5 bugs found and reported with screenshots

The Fernbrook Demo Shop is a small invented shop built for this sample. Four
bugs were seeded in it on purpose; the checks also found a fifth that was not
planted. It is not a client site.

## The brief

"We run a small online shop. Before we push the next release, we want someone
to click through search, basket and newsletter sign-up on desktop and on a
phone-sized screen. Tell us what is broken, how bad it is, and how to reproduce
it, in a report our developer can work from. After the fixes, check again."

## What was delivered

- [`sample_output/QA_REPORT.md`](sample_output/QA_REPORT.md): the client report.
  A "fix these first" table, scope and coverage, each bug with steps to
  reproduce, expected and actual result and an annotated screenshot, a table of
  all checks, and limitations.
- [`sample_output/screenshots/`](sample_output/screenshots/): one annotated
  screenshot per bug, labelled with the check that found it, plus the start page
  on desktop and phone.
- [`sample_output/REGRESSION_CHECKLIST.md`](sample_output/REGRESSION_CHECKLIST.md):
  a checklist to run before each release. Every item is also an automated check.
- [`sample_output/retest-after-fixes/QA_REPORT.md`](sample_output/retest-after-fixes/QA_REPORT.md):
  the retest of `demo-shop-fixed/`, the same shop with the five bugs fixed.
- `sample_output/results.json`: every check with expected and observed values,
  for tracking tools.
- `qa_run.py`: the ten scripted checks, one function each, with area, steps,
  expected result and severity declared next to the code. `qa_core.py`: report
  and checklist rendering, no browser needed.
- `demo-shop/` (seeded bugs) and `demo-shop-fixed/` (fixed copy), served on
  127.0.0.1 only during the run.

## Results

From `qa_run.py` against `demo-shop/`, in Chromium on two viewports
(desktop 1366 x 900, phone 375 x 812 with touch emulation):

- 10 checks: 5 passed, 5 failed.
- 5 bugs: 2 high, 2 medium, 1 low.

| Bug | Severity | What is wrong | Check |
|---|---|---|---|
| B1 | High | Basket total does not update when the quantity changes | C3 |
| B2 | High | "Go to checkout" is cut off on phones: 75% of the button is visible | C9 |
| B3 | Medium | An incomplete email address (`name@`) is accepted | C6 |
| B4 | Medium | The quantity box accepts 0, -1 and 1.5 (not planted on purpose) | C10 |
| B5 | Low | The "Shipping & returns" footer link returns HTTP 404 | C8 |

Retest with `--target fixed` against `demo-shop-fixed/`:
10 checks, 10 passed, 0 failed.

## Run it yourself

The commands start at the repository root. Each run writes to a new folder
(default `qa_output/seeded/` and `qa_output/retest-after-fixes/`) and stops
instead of overwriting a folder that already has files. Use `--out NEW_FOLDER`
for another run.

Windows PowerShell:

```powershell
cd 03-web-qa-demo-shop
py -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt
py -m playwright install chromium
python qa_run.py                     # seeded shop -> qa_output\seeded\
python qa_run.py --target fixed      # retest -> qa_output\retest-after-fixes\
python -m pytest -q
```

With Microsoft Edge installed you can skip the Chromium download:
`python qa_run.py --channel msedge`, and for the tests
`$env:QA_CHANNEL = "msedge"; python -m pytest -q`.

macOS / Linux:

```bash
cd 03-web-qa-demo-shop
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python -m playwright install chromium
python qa_run.py
python qa_run.py --target fixed
python -m pytest -q
```

To use a Chromium binary that is already installed, point `QA_CHROMIUM_PATH`
at it: `export QA_CHROMIUM_PATH=/path/to/chromium` (bash) or
`$env:QA_CHROMIUM_PATH = "C:\path\to\chrome.exe"` (PowerShell).

## How it was verified

```bash
QA_CHROMIUM_PATH=/path/to/chromium python -m pytest -q
```

Result: 26 passed. 24 tests run offline: helpers, the check registry, and that
the committed report, checklist, screenshots and this README match
`results.json`. 2 tests run the full browser suite on both shop copies and
assert the numbers above. Without a browser those 2 are skipped with the
reason, and 24 pass. `ruff check .` and `ruff format --check .` pass.

## Limits

- The shop is an invented demo with seeded bugs, not a client site.
- These are scripted browser checks for known flows, not an open-ended manual
  session.
- Phone results come from viewport and touch emulation in a desktop browser
  engine, not from real devices.
- One browser engine per run (Chromium by default, Edge with `--channel msedge`).
- No security, load, accessibility audit or payment testing. Checkout itself is
  out of scope: the demo shop stops at the checkout button.
- The checks are scripted for this shop. A real site needs its own checks, which
  is the work a QA order covers.

## Kurzfassung (Deutsch)

Dieses Beispiel zeigt geskriptete Browser-Checks für einen erfundenen Demo-Shop,
in den absichtlich vier Fehler eingebaut wurden; es ist keine Kundenseite. Zehn
Checks mit Playwright laufen auf Desktop und auf einer emulierten
Smartphone-Breite und finden 5 Fehler (2 hoch, 2 mittel, 1 niedrig), darunter
einen, der nicht absichtlich eingebaut war. Der Bericht enthält für jeden Fehler
Schritte zur Reproduktion, erwartetes und tatsächliches Ergebnis sowie einen
markierten Screenshot. Eine Regressions-Checkliste und ein Nachtest der
korrigierten Kopie (10 von 10 Checks bestanden) gehören dazu.

---
Self-directed sample on synthetic data, not client work.

AI disclosure: I work with AI coding tools, which do most of the implementation and drafting. Every result is tested before delivery, and I remain accountable for it.
