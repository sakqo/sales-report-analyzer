"""Generate a weekly sales analysis report.

Pipeline:
  1. analytics.py computes the facts (weekly stats + detected anomalies) in pure Python.
  2. This script hands those facts to the Anthropic API, which writes the narrative report.
  3. The report is printed and saved to reports/.

Computing the numbers in code (not in the model) keeps the report cheap, deterministic,
and trustworthy — the model describes and prioritizes; it doesn't do the arithmetic.

Usage:
    python src/analyze.py                 # latest complete week in the data
    python src/analyze.py --week 2025-08-04   # week containing this date
    python src/analyze.py --stats-only    # print computed facts, skip the API call

Requires ANTHROPIC_API_KEY (see .env.example). Install deps: pip install -r requirements.txt
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import date
from pathlib import Path

import analytics

MODEL = "claude-opus-4-8"
ROOT = Path(__file__).resolve().parent.parent
DEFAULT_CSV = ROOT / "data" / "sales_2025.csv"
REPORTS_DIR = ROOT / "reports"

SYSTEM_PROMPT = """\
You are a retail analyst writing the weekly sales report for a small retail business.
Title the report "Weekly Sales Report" with the week's date range; never invent or use a
company or brand name in the report.
You will be given a JSON object with the week's computed figures and a list of anomalies
that were already detected by a statistics pipeline. The numbers are authoritative — do not
recompute or second-guess them, and do not invent figures that aren't in the data.

Write a concise, plain-language markdown report for the owner (no jargon, no filler). Cover:
- A one-line headline: how the week went overall (revenue, vs last week, vs the recent baseline).
- What drove the change — call out the top gaining and declining products by name.
- Every anomaly in `anomalies_in_week`, explained in business terms: what likely happened,
  whether it's real demand or a data problem, and what the owner should check or do next.
- One or two forward-looking notes if the seasonal pattern suggests something.

Lead with the outcome. Keep it readable and specific; a busy owner should get the picture in
under a minute. Format currency as $X,XXX. Do not include a preamble like "Here is the report".

Style rule: never use em dashes anywhere in the report. Use commas, periods, semicolons,
or a single hyphen instead; semicolons are welcome."""


def _load_env(env_path: Path) -> None:
    """Minimal .env loader so we don't add python-dotenv just to read one key."""
    if not env_path.exists():
        return
    for line in env_path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        os.environ.setdefault(key.strip(), value.strip())


def format_facts(context: dict) -> str:
    """Human-readable digest of the computed facts (used for --stats-only and logging)."""
    rw = context["reporting_week"]
    lines = [
        f"Bean & Leaf — week of {rw['start']} to {rw['end']} (ISO week {rw['iso_week']})",
        f"  Revenue:        ${context['week_revenue']:,.0f}",
        f"  vs last week:   {context['wow_change_pct']:+}%" if context['wow_change_pct'] is not None else "  vs last week:   n/a",
        f"  vs {context['baseline']['weeks']}-wk baseline: "
        f"{context['baseline']['vs_baseline_pct']:+}% (avg ${context['baseline']['avg_weekly_revenue']:,.0f})"
        if context['baseline']['vs_baseline_pct'] is not None else "  vs baseline:    n/a",
        "  By product:",
    ]
    for p in context["by_product"]:
        wow = f"{p['wow_change_pct']:+}%" if p["wow_change_pct"] is not None else "n/a"
        lines.append(f"    {p['product']:<16} ${p['revenue']:>8,.0f}  ({p['share_pct']:>4}% share, WoW {wow})")
    if context["anomalies_in_week"]:
        lines.append(f"  Anomalies flagged this week: {len(context['anomalies_in_week'])}")
        for a in context["anomalies_in_week"]:
            lines.append(f"    [{a['severity']}] {a['description']}")
    else:
        lines.append("  Anomalies flagged this week: none")
    return "\n".join(lines)


def generate_report(context: dict) -> str:
    """Call the Anthropic API to turn the computed facts into a narrative report."""
    try:
        import anthropic
    except ImportError:
        sys.exit("The 'anthropic' package is not installed. Run: pip install -r requirements.txt")

    client = anthropic.Anthropic()  # reads ANTHROPIC_API_KEY / ant-login profile
    facts_json = json.dumps(context, indent=2)

    # Stream so a long report doesn't risk an HTTP timeout; adaptive thinking lets the
    # model reason about the anomalies before writing.
    with client.messages.stream(
        model=MODEL,
        max_tokens=2000,
        system=SYSTEM_PROMPT,
        thinking={"type": "adaptive"},
        messages=[{
            "role": "user",
            "content": f"Write this week's report from these figures:\n\n```json\n{facts_json}\n```",
        }],
    ) as stream:
        message = stream.get_final_message()

    return "".join(block.text for block in message.content if block.type == "text").strip()


def main() -> None:
    parser = argparse.ArgumentParser(description="Generate a weekly sales report.")
    parser.add_argument("--csv", default=str(DEFAULT_CSV), help="Path to the sales CSV.")
    parser.add_argument("--week", help="Report on the week containing this YYYY-MM-DD date "
                                       "(default: latest complete week).")
    parser.add_argument("--stats-only", action="store_true",
                        help="Print computed facts and exit without calling the API.")
    args = parser.parse_args()

    _load_env(ROOT / ".env")

    rows = analytics.load_rows(args.csv)
    reporting_week = analytics.week_start(date.fromisoformat(args.week)) if args.week else None
    context = analytics.build_week_context(rows, reporting_week=reporting_week)

    print(format_facts(context), file=sys.stderr)
    print("-" * 70, file=sys.stderr)

    if args.stats_only:
        return

    report = generate_report(context)
    print(report)

    REPORTS_DIR.mkdir(exist_ok=True)
    out_path = REPORTS_DIR / f"report_{context['reporting_week']['start']}.md"
    out_path.write_text(report + "\n", encoding="utf-8")
    print(f"\n[saved to {out_path.relative_to(ROOT)}]", file=sys.stderr)


if __name__ == "__main__":
    main()
