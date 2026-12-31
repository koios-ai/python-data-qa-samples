# Verified website briefs: 10 facts kept with the page's own sentence, 6 unsupported ones dropped

## The brief

"We want a short brief on every prospect from its website: what they sell, who they sell to
and anything notable. A language model reads the pages, but it keeps adding facts that are
not there, and many sites come back empty. Every fact needs the sentence that supports it,
and our code should throw out the rest."

## What was delivered

- A Python module that reads the homepage and about page and returns one structured brief
  per company.
- The model only suggests facts. Code then looks for the supporting sentence on the page.
  If there is none, the fact is dropped and listed with the reason.
- If the model rewords a sentence instead of quoting it, the brief shows the real sentence
  from the page. True facts are not lost, and no reworded quote gets through.
- A site that needs JavaScript is opened in a headless browser. A site that stays broken is
  skipped, and the other companies continue.

### Technical details

- `briefs.py`: `Runner` (async, `httpx`, limited number of parallel companies, retries with
  growing waits on 429, 5xx, network errors and a busy model) and the checking functions.
  Output is validated with Pydantic.
- Reading a site: `robots.txt` is respected, also for redirect targets, and `/about-us` is
  tried if `/about` does not exist. A bad about page does not lose the homepage.
- When to use the browser: the plain HTML is cleaned first (menus, cookie banners, footers,
  scripts, comments and hidden elements removed). If fewer than 200 readable characters
  remain, or little more than "please enable JavaScript", the page is rendered with
  Playwright. The size of the HTML says nothing, because a JavaScript app ships a lot of
  code and an empty page.
- Checking a quote: first an exact match, ignoring case, spacing and quote marks. Otherwise
  the closest sentence is taken if it has at least 85% of the quote's content words, mostly
  in the same order, and all its numbers and currencies. Words such as "not", "don't",
  "except" or "stopped" must agree both times, so "850 offices" is never accepted from
  "85 offices", and "ships outside the EU" is never accepted from "We don't ship outside
  the EU".
- Checking the claim: it must share its numbers, its negations and at least half of its
  content words with that sentence.
- Token counts and cost are logged per company from prices you set.
- `Model` is a small interface. Each provider needs one adapter with one method.
- `demo_briefs.py`: a local web server with six invented companies in `sites/`, including a
  JavaScript-only site, one that is busy twice, and one that always fails.

## Results

From `python demo_briefs.py sample_output` (full briefs in `sample_output/briefs.json`):

```
brightloom: ok, 3 kept, 1 dropped, 0 retries, browser for 0 pages, $0.001835
    dropped: Raised a seed round (no sentence on the page supports the quote)
harborline: ok, 1 kept, 2 dropped, 2 retries, browser for 0 pages, $0.001227
    dropped: Supplies 850 offices (no sentence on the page supports the quote)
    dropped: Supplies more than 100 offices (the claim has a number that its sentence does not have)
northpeak-bikes: ok, 3 kept, 2 dropped, 0 retries, browser for 0 pages, $0.001682
    dropped: Is the market leader for cargo bikes (the claim says something its sentence does not)
    dropped: Offers more than 10,000 products (no sentence on the page supports the quote)
olive-and-oak: skipped, 0 kept, 0 dropped, 2 retries, browser for 0 pages, $0.000000
    skipped: HTTPStatusError: Server error '500 Internal Server Error'
quillstone: ok, 1 kept, 1 dropped, 0 retries, browser for 0 pages, $0.001221
    dropped: Ships outside the European Union (no sentence on the page supports the quote)
tidewell: ok, 2 kept, 0 dropped, 0 retries, browser for 2 pages, $0.001438
total: 5 of 6 companies done, 10 facts kept (2 with the quote replaced by the real sentence), 6 dropped, $0.007403
```

`tests/test_briefs_demo.py` repeats the run, compares it with the files and the lines above, and
checks that every kept sentence is really on its page.

## Run it yourself

Python 3.11 or newer. Windows PowerShell, from the root of the cloned repository:

```powershell
cd 07-verified-website-briefs
py -m pip install -r requirements.txt
py -m playwright install chromium
py demo_briefs.py my_run
py -m pytest -q
```

On macOS or Linux, use `python3` instead of `py`.

## How it was verified

```bash
python -m pytest -q      # 67 passed
ruff check .
ruff format --check .
```

## Limits

- **No live language model was used here.** The model replies in `sites/model_replies.json`
  are written by hand to contain good quotes, reworded quotes and invented facts. The page
  downloads, retries, browser rendering and checks are real, against the local server.
  Provider adapters for OpenAI or Anthropic are not part of this sample.
- The check compares words, numbers, order and negation. It does not understand meaning, so
  a claim can still overstate its sentence, and one swapped word in a long quote can pass.
  That is why claim and sentence are shown side by side for a spot check.
- The limits (85%, half of the claim, 200 characters) were chosen on invented text. On real
  sites they should be tuned with a hand-checked set.
- Checking is tuned for English text.

## German summary

A short German summary is in [README.de.md](README.de.md).

---
Self-directed sample on synthetic data, not client work.

AI disclosure: I work with AI coding tools, which do most of the implementation and drafting. Every result is tested before delivery, and I remain accountable for it.
