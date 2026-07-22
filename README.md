**Live demo:** https://sales-report-analyzer.onrender.com (free hosting; the first load may take about 45 seconds to wake up)

# Sales Report Analyzer

Analyzes daily retail sales data and generates a weekly analysis report using the
Anthropic API, with the goal of emailing it automatically on a schedule.

This is a small demo project for a fictional café/retail shop, **"Bean & Leaf."**

## Roadmap

- [x] **1. Project structure + sample data** — a full year of realistic daily sales
      with seasonal patterns and a few hidden anomalies to be discovered.
- [x] **2. Analysis script** — reads the CSV, computes weekly stats + detects anomalies
      in pure Python, then asks the Anthropic API to write the narrative report.
- [x] **3. Email + scheduling** — renders the report to an HTML email and sends it over
      SMTP; a GitHub Actions workflow runs it weekly in the cloud.

### Design: compute the facts in code, let the model narrate

Anomaly detection and all arithmetic happen in [analytics.py](src/analytics.py) (pure
stdlib, no API, unit-testable offline). The model receives those facts as JSON and writes
the report — it describes and prioritizes, it doesn't do the math. That keeps reports
cheap, deterministic, and trustworthy, and means the whole analytics layer runs with no
API key at all (`--stats-only`).

The detectors are robust (median/MAD, not mean/stdev, so one outlier day doesn't poison
the baseline) and each targets a different anomaly *shape*: a hard multi-day dip, a
one-day spike, a revenue-per-unit data error, and a slow sustained decline.

## Project layout

```
sales-report-analyzer/
├── README.md
├── requirements.txt          # deps for the analysis/email steps (generator needs none)
├── .env.example              # copy to .env and fill in secrets
├── .gitignore
├── data/
│   ├── sales_2025.csv        # generated sample data (run the generator)
│   └── ANOMALIES_ANSWER_KEY.md  # what the hidden anomalies are (for verification)
├── reports/                  # generated reports land here
├── .github/workflows/
│   └── weekly-report.yml     # step 3 — cloud schedule (Mondays)
├── webapp/                   # Flask web UI (imports src/ unchanged)
│   ├── app.py                # upload page + /analyze endpoint
│   └── templates/
│       ├── index.html        # CSV upload form
│       └── report.html       # rendered report fragment
├── tests/
│   └── test_anomalies.py
└── src/
    ├── generate_sample_data.py  # step 1 — sample data generator
    ├── analytics.py             # step 2 — computes weekly stats + detects anomalies
    ├── analyze.py               # step 2 — CLI: facts → Anthropic API → report
    └── email_report.py          # step 3 — render to HTML email + send over SMTP
```

## Quick start

Generate the sample dataset (no dependencies required):

```bash
python src/generate_sample_data.py
```

This writes `data/sales_2025.csv` — one row per product per day for all of 2025.

Then run the analysis. The computed-facts view needs nothing installed:

```bash
python src/analyze.py --stats-only                 # latest complete week
python src/analyze.py --stats-only --week 2025-08-04   # a specific week
```

To generate the full narrative report, install deps and set your API key:

```bash
pip install -r requirements.txt
cp .env.example .env          # then edit .env and add ANTHROPIC_API_KEY
python src/analyze.py                     # writes reports/report_<week>.md
python src/analyze.py --week 2025-03-10   # report on the closure week
```

Interesting weeks to try (each contains one of the hidden anomalies): `2025-03-10`
(5-day closure), `2025-05-12` (viral spike), `2025-08-04` (Latte pricing glitch),
`2025-10-27` (muffin decline).

## Emailing the report

[email_report.py](src/email_report.py) renders the report to an HTML email (with a
plain-text fallback) and sends it over SMTP using only the standard library.

```bash
python src/email_report.py --dry-run --no-api   # offline preview, no key/SMTP needed
python src/email_report.py --dry-run            # build via API, print instead of send
python src/email_report.py                      # build + send the latest week
python src/email_report.py --week 2025-08-04    # send a specific week
```

Set `SMTP_*`, `REPORT_FROM`, and `REPORT_TO` in `.env` (Gmail example: use an
[app password](https://support.google.com/accounts/answer/185833), not your login).

## Scheduling

The included GitHub Actions workflow ([weekly-report.yml](.github/workflows/weekly-report.yml))
runs the report **every Monday at 08:00 UTC** in the cloud — no always-on machine required.
Add `ANTHROPIC_API_KEY` and the `SMTP_*` / `REPORT_*` values as repository
**Actions secrets**, and use the "Run workflow" button to test it on demand.

Prefer to run it on your own machine instead? Schedule `python src/email_report.py`
with **Windows Task Scheduler** or **cron** (`0 8 * * 1 python /path/to/src/email_report.py`).

## Web app

A small Flask UI wraps the same pipeline — upload a CSV in the browser, get the report
back as formatted HTML. It imports the `src/` modules unchanged; there's no database and
no accounts.

```bash
pip install -r requirements.txt
export ANTHROPIC_API_KEY=...          # or put it in .env
python webapp/app.py                  # http://127.0.0.1:5000
```

- `GET /` — upload page.
- `POST /analyze` — validates the CSV has the required columns (`date, product,
  units_sold, revenue`) and rejects anything else, runs the analytics + narrative
  pipeline, and returns the report as HTML.

**The API key stays on the server** — it's read from the environment by the SDK inside
`analyze.generate_report` and is never sent to the browser. Uploads are capped at 10 MB
and written to a server-controlled temp file (the user's filename never touches disk).
The model's output is HTML-escaped before rendering.

## Tests

[tests/test_anomalies.py](tests/test_anomalies.py) verifies the detectors against the
[answer key](data/ANOMALIES_ANSWER_KEY.md): all four injected anomalies must be caught,
and nothing else — in particular, Cold Brew's seasonal winter fade must never be reported
as a decline, in any of the 52 reporting weeks.

```bash
pip install -r requirements-dev.txt
pytest
```

The decline detector uses **structural-break detection** (a sharp, sustained step down)
rather than a recent-vs-prior-window comparison. That comparison had two flaws the tests
now guard against: it normalized away declines that started earlier (so a drop from
October was invisible by December), and it mistook seasonal fades for declines. The
break-based approach baselines against the product's pre-break level (so age doesn't
matter) and keys on the *sharpness* of the drop (so gradual seasonal fades are ignored).

## Stress test (multi-location)

A second, larger dataset exercises location-aware detection:

```bash
python src/generate_large_dataset.py    # data/sales_large.csv — 65,790 rows, seeded
python tests/validate_large.py          # score + timings against the answer key
```

3 locations x 30 products x 2 years, with per-location traffic and weekly rhythm,
seasonality, and a growth trend. Eight hidden anomalies are documented in
[ANOMALIES_LARGE_ANSWER_KEY.md](data/ANOMALIES_LARGE_ANSWER_KEY.md) — including events
isolated to a single location, which `analytics.detect_anomalies_by_location` must catch
*and attribute to that location* (detectors run chain-wide plus once per location).
[tests/test_large_dataset.py](tests/test_large_dataset.py) asserts all 8 are caught with
correct attribution and zero false positives.

The stress test drove two detector improvements: daily outliers are now judged against
their **own weekday's** robust baseline (so a weekend-heavy location's normal Saturday
isn't a "spike"), and a day must deviate **at least 20%** from that baseline as well as
being statistically extreme (a +12% wiggle can be 4-sigma in a tight distribution, but
it isn't a business anomaly).

## The dataset

Fictional café "Bean & Leaf" with six products. Columns:

| column       | description                                  |
|--------------|----------------------------------------------|
| `date`       | calendar date (`YYYY-MM-DD`)                 |
| `product`    | product name                                 |
| `units_sold` | integer units sold that day                  |
| `revenue`    | revenue in USD for that product that day     |

The data has realistic structure baked in:

- **Weekly rhythm** — weekday commuter traffic vs. weekends.
- **Yearly seasonality** — cold drinks peak in summer, hot drinks in winter,
  whole-bean bags spike around the December holidays.
- **Gentle growth trend** — the business grows modestly over the year.
- **Hidden anomalies** — a handful of unusual events are buried in the data for the
  analysis step to surface. See `data/ANOMALIES_ANSWER_KEY.md` if you want to peek.
