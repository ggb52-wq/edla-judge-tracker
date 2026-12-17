# EDLA Analyzer

A static website that counts civil orders and written opinions by judge in the U.S. District Court for the Eastern District of Louisiana. The page computes every figure in the browser from the JSON files in `data/`.

## How it updates

`.github/workflows/update.yml` checks the feed about every 15 minutes around the clock (each run makes four passes about 15 minutes apart, then starts the next run). Each pass:

1. reads the court's public CM/ECF RSS feed;
2. lists new written opinions on GovInfo (USCOURTS collection) and, about twice a day, searches the CourtListener API for new order-type docket entries;
3. classifies, de-duplicates, and appends new civil rows to `data/orders.json`, `data/opinions.json`, and the other data files;
4. commits the data when it changed, or else only `data/status.json`. The site re-reads the data on its own, so new rows appear within minutes.

The workflow needs the repository secrets `COURTLISTENER_TOKEN` (a CourtListener API key) and `GOVINFO_API_KEY` (an api.data.gov key). `CLAUDE.md` describes every source and file in detail.

## Data files

| File | Rows |
|---|---|
| `data/orders.json` | civil orders: date, time (Central), judge initials, case, doc #, title, event, source |
| `data/opinions.json` | written opinions: date, judge, case, doc #, title, event, R&R / merits / Rule 12 / Rule 56 flags, source |
| `data/judges.json` | the 16 active district judges, PACER initials, first day on the bench |
| `data/calendar.json` | court holidays, start dates of each log, and the "through" date |
| `data/runs.json` | one row per update that added data |

Baseline: PACER Written Opinions Reports (Jan. 1, 2022, to Oct. 20, 2026, less Dec. 22 to 31, 2025) and PACER Docket Activity Report, civil orders (9/17–10/16/2026).

## Counsel of record

`scripts/counsel.py` adds the attorneys and firms in each civil case from free public records: docket text, CourtListener's party lists (within a daily share of the account's calls), CourtListener's public file store, the Internet Archive's copies of filings and dockets, signature blocks and civil cover sheets in those filings (with OCR for scanned pages), and opinions. It buys nothing and does not read PACER or CM/ECF. Each entry names its source and a confidence level, and the site shows entries of high and medium confidence only. Email addresses, telephone and fax numbers, and street addresses are never kept. `scripts/counsel_appellate.py` keeps the attorneys who argued Louisiana appeals at the Fifth Circuit apart from district-court counsel, and `scripts/counsel_mdl.py` keeps the court-appointed leadership of each MDL apart from counsel in member cases.

Anyone can report counsel the records miss with the "Report counsel of record" issue form (`.github/ISSUE_TEMPLATE/counsel.yml`), which asks for a link to a public source and no PACER login. `.github/workflows/counsel_contrib.yml` runs `scripts/record_counsel.py`. The bot's reply repeats the answers exactly as they will be recorded. A submission is verified only when the repository owner opened the issue, or applied the label `counsel-verified` after the bot's reply that shows the answers (each reply ends with a hash of the answers, and the label must follow it); until then `data/counsel_contrib.json` holds only the issue number and a hash, never the answers. An edit that changes an answer returns the submission to pending, and closing or deleting the issue, or the owner removing the label, withdraws it.

## Local work

```
python -m unittest discover tests     # offline test of the updater
python -m http.server 8000            # then open http://localhost:8000
```

Methodology and limits: `methodology.html`.
