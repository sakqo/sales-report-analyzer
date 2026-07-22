"""Pure-Python sales analytics — no external dependencies, no API calls.

Reads the sales CSV and produces a structured "report context" for a given reporting
week: weekly totals, week-over-week and vs-baseline comparisons, a per-product
breakdown, top movers, and any anomalies detected in that window. Anomaly detection
runs over the whole dataset using robust statistics so the narrative step (analyze.py)
gets facts to describe rather than numbers to recompute.

Kept deliberately dependency-free (stdlib only) so it always runs and stays unit-testable
without a network or an API key.
"""

from __future__ import annotations

import csv
import statistics
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, timedelta
from pathlib import Path


# --- Data loading ---------------------------------------------------------------------

@dataclass(frozen=True)
class SaleRow:
    day: date
    product: str
    units: int
    revenue: float
    location: str = ""  # optional; "" for single-location datasets like sales_2025.csv


def load_rows(csv_path: str | Path) -> list[SaleRow]:
    rows: list[SaleRow] = []
    with open(csv_path, newline="", encoding="utf-8") as f:
        for r in csv.DictReader(f):
            rows.append(
                SaleRow(
                    day=date.fromisoformat(r["date"]),
                    product=r["product"],
                    units=int(r["units_sold"]),
                    revenue=float(r["revenue"]),
                    location=r.get("location", "") or "",
                )
            )
    if not rows:
        raise ValueError(f"No rows found in {csv_path}")
    return rows


# --- Week helpers ---------------------------------------------------------------------

def week_start(d: date) -> date:
    """Monday of the week containing d."""
    return d - timedelta(days=d.weekday())


def daily_revenue(rows: list[SaleRow]) -> dict[date, float]:
    out: dict[date, float] = defaultdict(float)
    for r in rows:
        out[r.day] += r.revenue
    return dict(out)


def weekly_revenue(rows: list[SaleRow]) -> dict[date, float]:
    out: dict[date, float] = defaultdict(float)
    for r in rows:
        out[week_start(r.day)] += r.revenue
    return dict(out)


def latest_complete_week(rows: list[SaleRow]) -> date:
    """Monday of the most recent week that has all 7 days present in the data."""
    last_day = max(r.day for r in rows)
    days_present = {r.day for r in rows}
    ws = week_start(last_day)
    # Walk back until we find a Monday whose full Mon–Sun span is in the data.
    while True:
        if all((ws + timedelta(days=i)) in days_present for i in range(7)):
            return ws
        ws -= timedelta(days=7)


# --- Anomaly detection (whole-dataset scan) -------------------------------------------

def _median_abs_deviation(values: list[float]) -> float:
    med = statistics.median(values)
    return statistics.median([abs(v - med) for v in values]) or 0.0


@dataclass
class Anomaly:
    kind: str            # "daily_dip" | "daily_spike" | "revenue_per_unit" | "product_decline"
    severity: str        # "high" | "medium"
    start: date
    end: date
    product: str | None
    description: str
    location: str | None = None  # None = chain-wide / whole dataset

    def to_dict(self) -> dict:
        return {
            "kind": self.kind,
            "severity": self.severity,
            "start": self.start.isoformat(),
            "end": self.end.isoformat(),
            "product": self.product,
            "location": self.location,
            "description": self.description,
        }


def detect_daily_outliers(rows: list[SaleRow], z: float = 3.5,
                          min_rel: float = 0.20) -> list[Anomaly]:
    """Flag days whose total revenue is far from the robust center for that weekday.

    Each day is compared to the median/MAD of its own weekday (Saturdays vs Saturdays),
    so a normal weekly rhythm — e.g. a weekend-heavy location running 25-30% above its
    weekday level every Sat/Sun — is baseline, not anomaly. Catches near-zero closure
    days, one-off spikes, and deep partial dips alike.

    A day must be both statistically extreme (robust z beyond ``z``) and materially
    large (at least ``min_rel`` away from the weekday median): in a tight distribution
    a +12% wiggle can be a 4-sigma event, but it isn't a business anomaly worth
    reporting. Real events (closures, storms, festivals) run 70-250% from baseline.
    """
    daily = daily_revenue(rows)

    by_weekday: dict[int, list[float]] = defaultdict(list)
    for d, v in daily.items():
        by_weekday[d.weekday()].append(v)
    baselines: dict[int, tuple[float, float]] = {}
    for wd, values in by_weekday.items():
        med = statistics.median(values)
        mad = _median_abs_deviation(values)
        # 1.4826 scales MAD to be comparable to a standard deviation for normal data.
        baselines[wd] = (med, 1.4826 * mad)

    anomalies: list[Anomaly] = []
    for d in sorted(daily):
        med, scale = baselines[d.weekday()]
        if scale == 0:
            continue
        score = (daily[d] - med) / scale
        if score <= -z and daily[d] <= med * (1 - min_rel):
            anomalies.append(Anomaly(
                "daily_dip", "high", d, d, None,
                f"Revenue ${daily[d]:,.0f} on {d:%a %Y-%m-%d} — far below the ${med:,.0f} "
                f"median for {d:%A}s (robust z={score:+.1f}).",
            ))
        elif score >= z and daily[d] >= med * (1 + min_rel):
            anomalies.append(Anomaly(
                "daily_spike", "high", d, d, None,
                f"Revenue ${daily[d]:,.0f} on {d:%a %Y-%m-%d} — far above the ${med:,.0f} "
                f"median for {d:%A}s (robust z={score:+.1f}).",
            ))
    return _merge_adjacent(anomalies)


def _merge_adjacent(anomalies: list[Anomaly]) -> list[Anomaly]:
    """Collapse consecutive same-kind daily anomalies into one span (e.g. a closure week)."""
    if not anomalies:
        return []
    anomalies = sorted(anomalies, key=lambda a: (a.kind, a.start))
    merged = [anomalies[0]]
    for a in anomalies[1:]:
        last = merged[-1]
        if a.kind == last.kind and a.start - last.end <= timedelta(days=1):
            last.end = a.end
        else:
            merged.append(a)
    # Re-word merged multi-day spans.
    for a in merged:
        if a.start != a.end:
            days = (a.end - a.start).days + 1
            verb = "at/near zero" if a.kind == "daily_dip" else "far above normal"
            a.description = (
                f"{days} consecutive days ({a.start:%Y-%m-%d} to {a.end:%Y-%m-%d}) with "
                f"revenue {verb} — a sustained event, not a one-day blip."
            )
    return merged


def detect_revenue_per_unit_outliers(rows: list[SaleRow], z: float = 5.0) -> list[Anomaly]:
    """Per product, flag days where revenue/unit is implausible vs that product's norm.

    Catches data-quality issues like a stray decimal inflating booked revenue while
    units look normal (real sales anomalies move units too; pure price glitches don't).
    """
    by_product: dict[str, list[SaleRow]] = defaultdict(list)
    for r in rows:
        if r.units > 0:
            by_product[r.product].append(r)

    anomalies: list[Anomaly] = []
    for product, prows in by_product.items():
        rpus = [r.revenue / r.units for r in prows]
        med = statistics.median(rpus)
        mad = _median_abs_deviation(rpus)
        if mad == 0:
            continue
        scale = 1.4826 * mad
        flagged = [r for r in prows if abs((r.revenue / r.units - med) / scale) >= z]
        if not flagged:
            continue
        flagged.sort(key=lambda r: r.day)
        example = flagged[len(flagged) // 2]
        anomalies.append(Anomaly(
            "revenue_per_unit", "high", flagged[0].day, flagged[-1].day, product,
            f"{product}: revenue-per-unit reads ~${example.revenue / example.units:,.2f} on "
            f"{len(flagged)} day(s) vs the usual ~${med:,.2f} — units look normal, so this is "
            f"likely a pricing/data-entry error, not real sales.",
        ))
    return anomalies


def detect_product_declines(rows: list[SaleRow], as_of: date | None = None,
                            pre_window: int = 6, recent_weeks: int = 4,
                            drop_threshold: float = 0.5, step_threshold: float = 0.4,
                            min_active_weeks: int = 3) -> list[Anomaly]:
    """Flag products whose weekly units *stepped down and stayed down* — a structural
    decline (discontinued item, lost supply), as opposed to a seasonal fade.

    Why not "recent weeks vs the prior N weeks": that windowed comparison has two failure
    modes. (1) It normalizes away declines that began earlier — once the depressed level
    fills the "prior" window, the drop vanishes, so a long-running decline goes unseen.
    (2) It can't tell a real drop from a seasonal fade (a summer drink winding down in
    winter looks identical to a discontinued product).

    Both are fixed by looking for a *structural break* instead:
      - The baseline is the product's own level in the `pre_window` weeks *before the
        break* — i.e. earlier in the year, from before the decline started. So a decline
        stays visible no matter how long ago it began (fix #1).
      - A genuine decline is a sharp step: one week drops far below the pre-break level and
        the level persists. Seasonal fades are gradual — no single week steps down by
        `step_threshold` — so they are not flagged (fix #2).

    Anchored at `as_of` (the reporting week); the break is only reported once the drop has
    persisted for at least `min_active_weeks` and is still depressed as of that week.
    """
    last_week = as_of if as_of is not None else week_start(max(r.day for r in rows))
    weeks = sorted(w for w in {week_start(r.day) for r in rows} if w <= last_week)
    if len(weeks) < pre_window + min_active_weeks:
        return []

    per_product: dict[str, dict[date, int]] = defaultdict(lambda: defaultdict(int))
    for r in rows:
        w = week_start(r.day)
        if w <= last_week:
            per_product[r.product][w] += r.units

    anomalies: list[Anomaly] = []
    for product in sorted(per_product):
        series = [per_product[product].get(w, 0) for w in weeks]
        n = len(series)

        # Scan for the break week with the largest sustained drop.
        best: tuple[int, float, float, float] | None = None  # (idx, pre, post, drop)
        for b in range(pre_window, n - min_active_weeks + 1):
            pre = statistics.median(series[b - pre_window:b])
            if pre <= 0:
                continue
            # Sharp step down to a *sustained* new level — use the median of the first few
            # post-break weeks, not a single week, so a one-off outlier (e.g. the closure
            # week, which zeroes every product for one week and then recovers) is not
            # mistaken for a structural break. Seasonal fades don't step this far this fast.
            near = statistics.median(series[b:b + min_active_weeks])
            if near > (1 - step_threshold) * pre:
                continue
            post = statistics.median(series[b:])  # level from the break through now
            drop = 1 - post / pre
            if drop < drop_threshold:
                continue
            if best is None or drop > best[3]:
                best = (b, pre, post, drop)

        if best is None:
            continue
        b, pre, post, drop = best

        # Require the decline to still be active as of the reporting week (not recovered).
        recent = series[max(0, n - recent_weeks):]
        if statistics.mean(recent) > (1 - drop_threshold) * pre:
            continue

        break_week = weeks[b]
        anomalies.append(Anomaly(
            "product_decline", "medium", break_week, last_week + timedelta(days=6), product,
            f"{product}: weekly units stepped down from ~{pre:.0f} to ~{post:.0f} around "
            f"{break_week:%Y-%m-%d} and have stayed there — a {drop*100:.0f}% structural drop "
            f"(a sharp break, not a seasonal fade), still active as of the reporting week.",
        ))
    return anomalies


def detect_all_anomalies(rows: list[SaleRow]) -> list[Anomaly]:
    return (
        detect_daily_outliers(rows)
        + detect_revenue_per_unit_outliers(rows)
        + detect_product_declines(rows)
    )


def detect_anomalies_by_location(rows: list[SaleRow]) -> list[Anomaly]:
    """Location-aware detection: run every detector chain-wide (location=None) and again
    per location, so an anomaly isolated to one location is caught and attributed there.

    Chain-wide and per-location passes are complementary: a one-location closure barely
    moves the chain total (so only the per-location pass sees it), while a chain-wide
    event shows up in the aggregate even if it's mild at each individual location.
    Datasets without a location column just get the chain-wide pass.
    """
    anomalies = detect_all_anomalies(rows)  # chain-wide; location stays None
    locations = sorted({r.location for r in rows if r.location})
    for loc in locations:
        subset = [r for r in rows if r.location == loc]
        for a in detect_all_anomalies(subset):
            a.location = loc
            anomalies.append(a)
    return anomalies


# --- Weekly report context ------------------------------------------------------------

def _pct_change(new: float, old: float) -> float | None:
    if old == 0:
        return None
    return (new - old) / old * 100


def build_week_context(rows: list[SaleRow], reporting_week: date | None = None,
                       baseline_weeks: int = 8) -> dict:
    """Assemble everything the narrative step needs for one reporting week."""
    if reporting_week is None:
        reporting_week = latest_complete_week(rows)
    week_end = reporting_week + timedelta(days=6)
    prev_week = reporting_week - timedelta(weeks=1)

    wk = weekly_revenue(rows)
    week_rev = wk.get(reporting_week, 0.0)
    prev_rev = wk.get(prev_week, 0.0)

    baseline = [reporting_week - timedelta(weeks=i) for i in range(1, baseline_weeks + 1)]
    baseline_vals = [wk[w] for w in baseline if w in wk]
    baseline_avg = statistics.mean(baseline_vals) if baseline_vals else 0.0

    # Per-product breakdown for the reporting week + WoW.
    def product_totals(week: date) -> dict[str, dict[str, float]]:
        out: dict[str, dict[str, float]] = defaultdict(lambda: {"units": 0, "revenue": 0.0})
        for r in rows:
            if week_start(r.day) == week:
                out[r.product]["units"] += r.units
                out[r.product]["revenue"] += r.revenue
        return out

    this_wk = product_totals(reporting_week)
    last_wk = product_totals(prev_week)

    by_product = []
    for product in sorted(this_wk, key=lambda p: this_wk[p]["revenue"], reverse=True):
        rev = this_wk[product]["revenue"]
        prev = last_wk.get(product, {}).get("revenue", 0.0)
        by_product.append({
            "product": product,
            "units": int(this_wk[product]["units"]),
            "revenue": round(rev, 2),
            "share_pct": round(rev / week_rev * 100, 1) if week_rev else 0.0,
            "wow_change_pct": round(_pct_change(rev, prev), 1) if _pct_change(rev, prev) is not None else None,
        })

    # Movers: largest absolute revenue swings vs last week.
    movers = []
    for product in set(this_wk) | set(last_wk):
        rev = this_wk.get(product, {}).get("revenue", 0.0)
        prev = last_wk.get(product, {}).get("revenue", 0.0)
        movers.append((product, rev - prev))
    movers.sort(key=lambda m: m[1])
    top_gainers = [{"product": p, "revenue_change": round(d, 2)} for p, d in movers[::-1][:3] if d > 0]
    top_losers = [{"product": p, "revenue_change": round(d, 2)} for p, d in movers[:3] if d < 0]

    # Anomalies overlapping the reporting week. Daily/price anomalies are date-located;
    # product declines are computed relative to this reporting week.
    all_anoms = (
        detect_daily_outliers(rows)
        + detect_revenue_per_unit_outliers(rows)
        + detect_product_declines(rows, as_of=reporting_week)
    )
    in_week = [
        a.to_dict() for a in all_anoms
        if a.start <= week_end and a.end >= reporting_week
    ]

    daily = daily_revenue(rows)
    daily_series = [
        {"date": (reporting_week + timedelta(days=i)).isoformat(),
         "weekday": (reporting_week + timedelta(days=i)).strftime("%a"),
         "revenue": round(daily.get(reporting_week + timedelta(days=i), 0.0), 2)}
        for i in range(7)
    ]

    return {
        "business": "a small retail business",
        "reporting_week": {
            "start": reporting_week.isoformat(),
            "end": week_end.isoformat(),
            "iso_week": reporting_week.isocalendar().week,
        },
        "week_revenue": round(week_rev, 2),
        "prev_week_revenue": round(prev_rev, 2),
        "wow_change_pct": round(_pct_change(week_rev, prev_rev), 1) if _pct_change(week_rev, prev_rev) is not None else None,
        "baseline": {
            "weeks": len(baseline_vals),
            "avg_weekly_revenue": round(baseline_avg, 2),
            "vs_baseline_pct": round(_pct_change(week_rev, baseline_avg), 1) if _pct_change(week_rev, baseline_avg) is not None else None,
        },
        "by_product": by_product,
        "top_gainers": top_gainers,
        "top_losers": top_losers,
        "daily_revenue": daily_series,
        "anomalies_in_week": in_week,
    }
