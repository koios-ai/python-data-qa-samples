# Supplier quote comparison: 4 quotes in 4 formats, 4 open questions found

## The brief

"Our suppliers answer the same trip request in Excel, Word, PDF and e-mail. We need one
table that shows who offers what, what is missing and what it really costs. A language
model may read the quotes, but it must not invent a price or an included service."

## What was delivered

- One Excel workbook with three sheets: the comparison, the questions to send back to each
  supplier, and the evidence (file, line and the supplier's own words for every entry).
- The model only suggests what a quote says and cites the line. Code then checks the
  citation, the hotel name, the amount, the currency, "per person" or group, and "included"
  or "not included".
- What the checks cannot confirm becomes a question instead of a fact.
- A price for everything requested appears only when a quote has no open question left.
  The workbook does not pick a supplier. That decision stays with you.

### Technical details

- `compare.py`: readers for `.xlsx`, `.docx`, `.pdf` with text, and `.eml`; Pydantic models
  for the reply; the checks; and the workbook.
- `request.json`: the trip, the requested services with their search words, and an example
  exchange rate.
- `Model` is one function: file name and lines in, reply out. Each provider needs one small
  adapter.
- `make_quotes.py` writes the four invented quotes in `quotes/`.

## Results

From `python compare.py` (workbook in `sample_output/comparison.xlsx`):

```
Atlantic Bridge Travel: offered EUR 1432.00, for everything requested: 1432.00
Costa Verde Incoming: offered EUR 1298.00, for everything requested: open questions
  ask: The offer is for 3 nights, we asked for 4. Can you requote?
  ask: Airport transfers: please confirm. The offer says "Arrival transfer only, the departure transfer is not included".
Rio Azul Tours: offered EUR 1196.00, for everything requested: open questions
  ask: City tax: please confirm. The offer says "City tax, paid at the hotel".
Tejo Connect: offered EUR 1521.00, for everything requested: open questions
  ask: City tax: is it included? The offer does not mention it.
```

- **Rio Azul Tours** looks cheapest at first: "EUR 598 per person". For two people that is
  EUR 1,196, the Sintra trip costs extra, and the model had missed the city tax line.
- **Costa Verde Incoming** quoted 3 nights instead of 4. The model called the airport
  transfers included, but the offer covers the arrival only.
- **Tejo Connect** never mentions the city tax. The model claimed it was included and cited
  a sentence that does not exist.

`tests/test_compare.py` repeats the run and compares it with the workbook and the lines above.

## Run it yourself

Python 3.11 or newer. Windows PowerShell, from the root of the cloned repository:

```powershell
cd 08-quote-comparison
py -m pip install -r requirements.txt
py compare.py quotes my_run
py -m pytest -q
```

On macOS or Linux, use `python3` instead of `py`.

## How it was verified

```bash
python -m pytest -q      # 59 passed
ruff check .
ruff format --check .
```

## Limits

- **No live language model was used here.** The replies in `model_replies.json` are written
  by hand and contain three planted mistakes. Reading the files, the checks and the workbook
  are real.
- The suppliers, prices and the exchange rate are invented.
- Scanned PDFs and photos are reported as unreadable. They would need text recognition first.
- WhatsApp is not connected. A message would have to arrive as text or as a file.
- The checks compare words and numbers in English quotes. They do not understand meaning, so
  an unusual wording can still slip through, and so can an extra charge written next to a
  service, such as "Breakfast EUR 15". A person should compare the result with the
  evidence sheet before anything goes to a customer.

## German summary

A short German summary is in [README.de.md](README.de.md).

---
Self-directed sample on synthetic data, not client work.

AI disclosure: I work with AI coding tools, which do most of the implementation and drafting. Every result is tested before delivery, and I remain accountable for it.
