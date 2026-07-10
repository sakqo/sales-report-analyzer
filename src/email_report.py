"""Build the weekly report and email it.

Reuses the analytics + narrative pipeline from analyze.py, renders the markdown report
into a simple HTML email (with a plain-text fallback), and sends it over SMTP using the
stdlib — no extra dependencies. Designed to be run on a schedule (see the GitHub Actions
workflow in .github/workflows/, or Windows Task Scheduler / cron).

Usage:
    python src/email_report.py                 # build (via API) + send for the latest week
    python src/email_report.py --week 2025-08-04
    python src/email_report.py --dry-run       # build + print the email, don't send
    python src/email_report.py --dry-run --no-api   # offline preview (uses computed digest,
                                                     # no API key needed) — for testing

Config comes from environment / .env (see .env.example):
    ANTHROPIC_API_KEY, SMTP_HOST, SMTP_PORT, SMTP_USER, SMTP_PASSWORD, REPORT_FROM, REPORT_TO
"""

from __future__ import annotations

import argparse
import os
import smtplib
import sys
from datetime import date
from email.message import EmailMessage
from html import escape
from pathlib import Path

import analytics
import analyze  # reuse _load_env, generate_report, format_facts, build_week_context

ROOT = Path(__file__).resolve().parent.parent


# --- Report body ----------------------------------------------------------------------

def report_markdown(context: dict, use_api: bool) -> str:
    """Return the report as markdown. With use_api, the model writes it; otherwise fall
    back to the computed-facts digest so the email can be built/tested without a key."""
    if use_api:
        return analyze.generate_report(context)
    digest = analyze.format_facts(context)
    return f"# Weekly report (computed digest — offline preview)\n\n```\n{digest}\n```"


def markdown_to_html(md: str) -> str:
    """Tiny markdown → HTML converter, enough for these reports (headings, bold, bullets,
    paragraphs, code blocks). Not a general-purpose parser — just what analyze.py emits."""
    html_lines: list[str] = []
    in_list = False
    in_code = False

    def close_list() -> None:
        nonlocal in_list
        if in_list:
            html_lines.append("</ul>")
            in_list = False

    def inline(text: str) -> str:
        text = escape(text)
        # bold: **x**  →  <strong>x</strong>
        while "**" in text:
            text = text.replace("**", "<strong>", 1).replace("**", "</strong>", 1)
        return text

    for raw in md.splitlines():
        line = raw.rstrip()
        if line.strip().startswith("```"):
            if in_code:
                html_lines.append("</pre>")
                in_code = False
            else:
                close_list()
                html_lines.append('<pre style="background:#f4f1ea;padding:12px;'
                                   'border-radius:6px;overflow-x:auto;font-size:13px">')
                in_code = True
            continue
        if in_code:
            html_lines.append(escape(line))
            continue
        if not line.strip():
            close_list()
            continue
        if line.startswith("### "):
            close_list(); html_lines.append(f"<h3>{inline(line[4:])}</h3>")
        elif line.startswith("## "):
            close_list(); html_lines.append(f"<h2>{inline(line[3:])}</h2>")
        elif line.startswith("# "):
            close_list(); html_lines.append(f"<h1>{inline(line[2:])}</h1>")
        elif line.lstrip().startswith(("- ", "* ")):
            if not in_list:
                html_lines.append("<ul>"); in_list = True
            html_lines.append(f"<li>{inline(line.lstrip()[2:])}</li>")
        else:
            close_list(); html_lines.append(f"<p>{inline(line)}</p>")

    if in_code:
        html_lines.append("</pre>")
    close_list()

    body = "\n".join(html_lines)
    return (
        '<div style="font-family:-apple-system,Segoe UI,Helvetica,Arial,sans-serif;'
        'max-width:640px;margin:auto;color:#1a1a1a;line-height:1.5">'
        f"{body}</div>"
    )


# --- Email assembly + send ------------------------------------------------------------

def build_message(context: dict, markdown: str) -> EmailMessage:
    rw = context["reporting_week"]
    subject = (f"Bean & Leaf weekly report — {rw['start']} to {rw['end']} "
               f"(${context['week_revenue']:,.0f})")

    msg = EmailMessage()
    msg["Subject"] = subject
    msg["From"] = _require_env("REPORT_FROM")
    msg["To"] = _require_env("REPORT_TO")
    msg.set_content(markdown)  # plain-text fallback (markdown reads fine as text)
    msg.add_alternative(markdown_to_html(markdown), subtype="html")
    return msg


def _require_env(key: str) -> str:
    value = os.environ.get(key)
    if not value:
        sys.exit(f"Missing required environment variable: {key} (see .env.example)")
    return value


def send_message(msg: EmailMessage) -> None:
    host = _require_env("SMTP_HOST")
    port = int(os.environ.get("SMTP_PORT", "587"))
    user = _require_env("SMTP_USER")
    password = _require_env("SMTP_PASSWORD")

    with smtplib.SMTP(host, port) as server:
        server.starttls()
        server.login(user, password)
        server.send_message(msg)


def main() -> None:
    parser = argparse.ArgumentParser(description="Build and email the weekly sales report.")
    parser.add_argument("--csv", default=str(ROOT / "data" / "sales_2025.csv"))
    parser.add_argument("--week", help="Week containing this YYYY-MM-DD (default: latest complete).")
    parser.add_argument("--dry-run", action="store_true", help="Build and print; do not send.")
    parser.add_argument("--no-api", action="store_true",
                        help="Skip the API call; use the computed digest as the body "
                             "(offline testing).")
    args = parser.parse_args()

    analyze._load_env(ROOT / ".env")

    rows = analytics.load_rows(args.csv)
    reporting_week = analytics.week_start(date.fromisoformat(args.week)) if args.week else None
    context = analytics.build_week_context(rows, reporting_week=reporting_week)

    markdown = report_markdown(context, use_api=not args.no_api)

    if args.dry_run:
        # Build the message only if the address env vars are present; otherwise just show
        # the rendered content so the pipeline can be previewed with no config at all.
        print(f"Subject: Bean & Leaf weekly report — {context['reporting_week']['start']} "
              f"to {context['reporting_week']['end']}\n", file=sys.stderr)
        print("----- MARKDOWN (plain-text part) -----")
        print(markdown)
        print("\n----- HTML part -----")
        print(markdown_to_html(markdown))
        return

    msg = build_message(context, markdown)
    send_message(msg)
    print(f"Sent: {msg['Subject']}\n  to {msg['To']}", file=sys.stderr)


if __name__ == "__main__":
    main()
