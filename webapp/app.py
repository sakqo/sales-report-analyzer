"""Flask web app around the existing sales-report-analyzer.

Routes:
  GET  /          upload page (choose a sales CSV, or try the bundled sample)
  POST /weeks     validate an uploaded CSV and list its weeks
  POST /analyze   validate the CSV, run the existing analytics + narrative pipeline,
                  and return the report as formatted HTML
  GET  /sample    return the bundled sample dataset (weeks, anomaly-flagged weeks, CSV)
                  so a visitor with no CSV can try the app via the same upload flow

The Anthropic API key is read from the environment on the server (via the SDK inside
analyze.generate_report) and is never sent to the browser. No database, no accounts.

The src/ modules are imported unchanged: analytics (stats + anomaly detection),
analyze (facts → Anthropic API → markdown report), and email_report.markdown_to_html
(markdown → safe HTML).

Run locally (Flask dev server):
    pip install -r requirements.txt
    export ANTHROPIC_API_KEY=...        # or put it in .env
    python webapp/app.py                # http://127.0.0.1:5000  (honors PORT if set)

Run in production (gunicorn, e.g. on Render — see DEPLOY.md):
    gunicorn webapp.app:app --bind 0.0.0.0:$PORT --workers 1
"""

from __future__ import annotations

import csv
import io
import math
import os
import sys
import tempfile
import threading
import time
from datetime import date, timedelta
from pathlib import Path

from flask import Flask, jsonify, render_template, request

# Import the existing modules unchanged. They use flat imports (e.g. `import analytics`),
# so src/ must be on the path before we import them.
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

import analytics          # noqa: E402  — stats + anomaly detection (stdlib only)
import analyze            # noqa: E402  — facts → Anthropic API → markdown report
from email_report import markdown_to_html  # noqa: E402  — markdown → escaped HTML

# Make ANTHROPIC_API_KEY (and friends) from .env available server-side.
analyze._load_env(ROOT / ".env")

EXPECTED_COLUMNS = ["date", "product", "units_sold", "revenue"]
MAX_UPLOAD_BYTES = 10 * 1024 * 1024  # 10 MB — reject oversized uploads outright

# Bundled 52-week synthetic sample dataset, so a visitor with no CSV of their own can try
# the app. Served by GET /sample and then fed into the normal upload flow client-side.
SAMPLE_CSV = ROOT / "data" / "sales_2025.csv"
_sample_lock = threading.Lock()
_sample_cache: dict | None = None  # computed once; the bundled CSV never changes

# In-memory rate limit: max report generations per IP per rolling window. Only actual
# generations count (invalid CSVs and missing-key errors don't burn quota). In-memory
# means per-process — run gunicorn with --workers 1 so there is a single counter, and
# note it resets on restart/redeploy. Fine for the free tier; use a shared store if you
# ever scale out.
RATE_LIMIT_MAX = 5
RATE_LIMIT_WINDOW_SECONDS = 3600
_rate_lock = threading.Lock()
_rate_buckets: dict[str, list[float]] = {}

app = Flask(__name__)
app.config["MAX_CONTENT_LENGTH"] = MAX_UPLOAD_BYTES


# --- Routes ---------------------------------------------------------------------------

@app.get("/")
def index():
    return render_template("index.html", expected_columns=EXPECTED_COLUMNS)


@app.post("/weeks")
def list_weeks():
    """Validate the uploaded CSV and return the weeks available for analysis, so the
    upload page can populate its week selector."""
    rows, err = _validated_rows(request.files.get("file"))
    if err is not None:
        return err
    weeks = sorted({analytics.week_start(r.day) for r in rows}, reverse=True)
    return jsonify(
        weeks=[w.isoformat() for w in weeks],
        default=_default_week(rows).isoformat(),
    )


@app.post("/analyze")
def analyze_upload():
    rows, err = _validated_rows(request.files.get("file"))
    if err is not None:
        return err

    # Which week to report on: an optional `week` field (a Monday from /weeks), else the
    # most recent complete week.
    week_param = request.form.get("week", "").strip()
    if week_param:
        try:
            reporting_week = analytics.week_start(date.fromisoformat(week_param))
        except ValueError:
            return _error(f"Invalid week value: {week_param!r}. Expected YYYY-MM-DD.", 400)
        if reporting_week not in {analytics.week_start(r.day) for r in rows}:
            return _error(f"The uploaded file has no data for the week of {week_param}.", 400)
    else:
        reporting_week = _default_week(rows)

    # Compute the facts (pure Python, no API) for the chosen week.
    context = analytics.build_week_context(rows, reporting_week=reporting_week)

    # 5. Generate the narrative — the key is read from the environment by the SDK here,
    #    entirely server-side.
    if not os.environ.get("ANTHROPIC_API_KEY"):
        return _error(
            "The server has no ANTHROPIC_API_KEY configured, so it can't generate the "
            "narrative report. Set it in the server environment and retry.", 503)
    retry_minutes = _rate_limit_or_record(_client_ip())
    if retry_minutes is not None:
        return _error(
            f"You've generated {RATE_LIMIT_MAX} reports in the last hour, which is the "
            f"limit. Please try again in about {retry_minutes} "
            f"minute{'s' if retry_minutes != 1 else ''}.", 429)
    try:
        markdown = analyze.generate_report(context)
    except Exception as exc:  # noqa: BLE001 — surface any API/SDK failure as a clean 502
        return _error(f"Report generation failed: {exc}", 502)

    report_html = markdown_to_html(markdown)  # escapes model output internally
    return render_template("report.html", report_html=report_html, context=context)


@app.get("/sample")
def sample_dataset():
    """Return the bundled sample dataset so a visitor with no CSV can try the app: its
    available weeks, the default week, which weeks contain flagged anomalies (so visitors
    know which are worth opening), and the CSV text itself. The client loads the CSV into
    the normal upload flow, so week listing and report generation stay on the existing
    /analyze path (rate limiting included) with no changes.

    Read-only and cached (the bundled CSV is static), so it does not count against the
    generation rate limit — same as /weeks."""
    global _sample_cache
    with _sample_lock:
        if _sample_cache is None:
            if not SAMPLE_CSV.exists():
                return _error("The sample dataset isn't available on this server.", 404)
            text = SAMPLE_CSV.read_text(encoding="utf-8")
            rows = analytics.load_rows(SAMPLE_CSV)
            weeks = sorted({analytics.week_start(r.day) for r in rows}, reverse=True)

            # A week is worth opening if its report would show at least one anomaly. Use
            # build_week_context per week so the badge matches exactly what the report
            # shows for that week (anomaly overlap is computed the same way).
            anomaly_weeks = {}
            for w in weeks:
                anoms = analytics.build_week_context(rows, reporting_week=w)["anomalies_in_week"]
                if anoms:
                    severities = {a["severity"] for a in anoms}
                    top = ("high" if "high" in severities
                           else "medium" if "medium" in severities else "low")
                    anomaly_weeks[w.isoformat()] = {"count": len(anoms), "severity": top}

            _sample_cache = {
                "weeks": [w.isoformat() for w in weeks],
                "default": _default_week(rows).isoformat(),
                "anomaly_weeks": anomaly_weeks,
                "filename": SAMPLE_CSV.name,
                "csv": text,
            }
    return jsonify(_sample_cache)


@app.errorhandler(413)
def too_large(_err):
    mb = MAX_UPLOAD_BYTES // (1024 * 1024)
    return _error(f"That file is too large (limit is {mb} MB).", 413)


# --- Helpers --------------------------------------------------------------------------

def _client_ip() -> str:
    """Client IP for rate limiting. Behind Render's proxy the real client IP arrives in
    X-Forwarded-For (first entry); locally it's remote_addr."""
    forwarded = request.headers.get("X-Forwarded-For", "")
    if forwarded:
        return forwarded.split(",")[0].strip()
    return request.remote_addr or "unknown"


def _rate_limit_or_record(ip: str) -> int | None:
    """If the IP is at its limit, return minutes until a slot frees up (do not record).
    Otherwise record this generation and return None."""
    now = time.time()
    with _rate_lock:
        stamps = [t for t in _rate_buckets.get(ip, [])
                  if now - t < RATE_LIMIT_WINDOW_SECONDS]
        if len(stamps) >= RATE_LIMIT_MAX:
            _rate_buckets[ip] = stamps
            oldest = min(stamps)
            return max(1, math.ceil((RATE_LIMIT_WINDOW_SECONDS - (now - oldest)) / 60))
        stamps.append(now)
        _rate_buckets[ip] = stamps
        return None


def _validated_rows(file):
    """Validate an uploaded CSV and parse it. Returns (rows, None) on success or
    (None, error_response) on failure. Shared by /weeks and /analyze."""
    # 1. A file must be present and look like a CSV.
    if file is None or not file.filename:
        return None, _error("No file was uploaded. Choose a CSV file and try again.", 400)
    if not file.filename.lower().endswith(".csv"):
        return None, _error("That doesn't look like a .csv file. Please upload a CSV.", 400)

    # 2. Read it as text (BOM-tolerant) and validate the header columns before anything else.
    try:
        text = file.read().decode("utf-8-sig")
    except UnicodeDecodeError:
        return None, _error("The file isn't valid UTF-8 text — is it really a CSV?", 400)

    header = _read_header(text)
    if header is None:
        return None, _error("The file appears to be empty.", 400)
    missing = [c for c in EXPECTED_COLUMNS if c not in header]
    if missing:
        return None, _error(
            f"CSV is missing required column(s): {', '.join(missing)}. "
            f"Expected columns are: {', '.join(EXPECTED_COLUMNS)}.", 400)

    # 3. Parse rows via the existing loader (writes to a server-controlled temp file so
    #    the user's filename never touches the filesystem).
    try:
        rows = _load_rows_from_text(text)
    except (ValueError, KeyError) as exc:
        return None, _error(f"Could not read the sales rows: {exc}", 400)
    if not rows:
        return None, _error("No data rows were found in the CSV.", 400)
    return rows, None


def _default_week(rows):
    """Most recent week with all 7 days present, else the latest week in the file.
    Computed here (not via analytics.latest_complete_week) because that helper walks
    back indefinitely and would hang on an uploaded CSV with no complete week."""
    days = {r.day for r in rows}
    mondays = sorted({analytics.week_start(d) for d in days}, reverse=True)
    for ws in mondays:
        if all((ws + timedelta(days=i)) in days for i in range(7)):
            return ws
    return mondays[0]


def _read_header(text: str) -> list[str] | None:
    reader = csv.reader(io.StringIO(text))
    try:
        return [h.strip() for h in next(reader)]
    except StopIteration:
        return None


def _load_rows_from_text(text: str) -> list:
    """Persist the upload to a temp file and hand it to analytics.load_rows unchanged."""
    tmp = tempfile.NamedTemporaryFile("w", suffix=".csv", delete=False,
                                      encoding="utf-8", newline="")
    try:
        tmp.write(text)
        tmp.close()
        return analytics.load_rows(tmp.name)
    finally:
        os.unlink(tmp.name)


def _error(message: str, status: int):
    return jsonify(error=message), status


if __name__ == "__main__":
    # Local development server. Debug (and the Werkzeug debugger) is opt-in via FLASK_DEBUG=1.
    # In production, gunicorn serves the app and binds the port itself (see DEPLOY.md);
    # PORT is honored here too so the dev server behaves consistently.
    port = int(os.environ.get("PORT", "5000"))
    app.run(host="127.0.0.1", port=port, debug=os.environ.get("FLASK_DEBUG") == "1")
