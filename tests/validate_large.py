"""Validate location-aware anomaly detection against ANOMALIES_LARGE_ANSWER_KEY.md.

Runs detect_anomalies_by_location on data/sales_large.csv and scores the result:

  * CAUGHT  — a planted anomaly has a detection of the right kind/product/date range at
              the exact scope it was planted (its location, or chain-wide for chain-wide
              events). Attribution must be correct.
  * MISSED  — no detection at the required scope.
  * CONSISTENT EXTRA — a detection that clearly corresponds to a planted anomaly but at a
              different scope (e.g. the chain-wide pass also noticing a one-location price
              glitch, or per-location echoes of a chain-wide storm). Correct behaviour,
              reported separately, never counted as a false positive.
  * FALSE POSITIVE — any detection that matches no planted anomaly at all. The target is
              zero: normal seasonality, weekly rhythm, and growth must never be flagged.

Also prints load/detection timings for the 65k-row file.

Run directly:  python tests/validate_large.py
"""

from __future__ import annotations

import sys
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path
from time import perf_counter

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
import analytics  # noqa: E402

CSV = ROOT / "data" / "sales_large.csv"
TOLERANCE = timedelta(days=14)  # decline break-week estimation is ~week-granular


@dataclass(frozen=True)
class Planted:
    id: str
    kinds: frozenset[str]
    product: str | None      # None = affects all products (day-level events)
    location: str | None     # None = chain-wide
    start: date
    end: date | None         # None = through the end of the dataset


PLANTED = [
    Planted("1 airport_closure",        frozenset({"daily_dip"}),        None,
            "Airport",  date(2024, 2, 5),  date(2024, 2, 10)),
    Planted("2 storm_dip",              frozenset({"daily_dip"}),        None,
            None,       date(2024, 12, 11), date(2024, 12, 11)),
    Planted("3 downtown_scone_pricing", frozenset({"revenue_per_unit"}), "Scone",
            "Downtown", date(2024, 11, 4),  date(2024, 11, 10)),
    Planted("4 suburb_sandwich_decline", frozenset({"product_decline"}), "Breakfast Sandwich",
            "Suburb",   date(2024, 9, 16),  None),
    Planted("5 chai_chain_decline",     frozenset({"product_decline"}),  "Chai Latte",
            None,       date(2025, 3, 3),   None),
    Planted("6 airport_conference",     frozenset({"daily_spike"}),      None,
            "Airport",  date(2025, 4, 14),  date(2025, 4, 18)),
    Planted("7 citywide_festival",      frozenset({"daily_spike"}),      None,
            None,       date(2025, 7, 12),  date(2025, 7, 12)),
    Planted("8 suburb_croissant_zero",  frozenset({"revenue_per_unit"}), "Croissant",
            "Suburb",   date(2025, 9, 8),   date(2025, 9, 12)),
]

# Products whose seasonality is strong — explicitly assert they are never flagged as
# declines (they fade every autumn/summer and must read as normal).
SEASONAL_PRODUCTS = {
    "Cold Brew", "Iced Latte", "Iced Tea", "Lemonade", "Frozen Mocha", "Berry Smoothie",
    "Hot Chocolate", "Soup Cup", "Mocha", "Whole Bean Bag", "Travel Mug",
}


def _matches(d, p: Planted, data_end: date) -> bool:
    """Kind, product, and date-range agreement (scope/location checked separately)."""
    if d.kind not in p.kinds:
        return False
    if p.product is not None:
        if d.product != p.product:
            return False
    elif d.product is not None:
        return False
    p_end = p.end or data_end
    return d.start <= p_end + TOLERANCE and d.end >= p.start - TOLERANCE


def run_validation(csv_path: Path = CSV) -> dict:
    t0 = perf_counter()
    rows = analytics.load_rows(csv_path)
    t_load = perf_counter() - t0

    t1 = perf_counter()
    detections = analytics.detect_anomalies_by_location(rows)
    t_detect = perf_counter() - t1

    data_end = max(r.day for r in rows)

    caught: dict[str, list] = {p.id: [] for p in PLANTED}
    consistent: list = []
    false_positives: list = []

    for d in detections:
        exact = [p for p in PLANTED if _matches(d, p, data_end) and d.location == p.location]
        loose = [p for p in PLANTED if _matches(d, p, data_end) and d.location != p.location]
        if exact:
            for p in exact:
                caught[p.id].append(d)
        elif loose:
            consistent.append((d, loose[0].id))
        else:
            false_positives.append(d)

    missed = [p for p in PLANTED if not caught[p.id]]
    return {
        "n_rows": len(rows),
        "t_load": t_load,
        "t_detect": t_detect,
        "n_detections": len(detections),
        "caught": {pid: ds for pid, ds in caught.items() if ds},
        "missed": missed,
        "consistent": consistent,
        "false_positives": false_positives,
        "detections": detections,
    }


def main() -> None:
    result = run_validation()

    print(f"Dataset: {CSV.name} — {result['n_rows']:,} rows")
    print(f"Timing:  load {result['t_load']:.2f}s, detection {result['t_detect']:.2f}s "
          f"({result['n_detections']} raw detections across chain + 3 locations)\n")

    n_caught = len(result["caught"])
    print(f"{'=' * 72}")
    print(f"SCORE: caught {n_caught}/{len(PLANTED)}, missed {len(result['missed'])}, "
          f"false positives {len(result['false_positives'])}")
    print(f"{'=' * 72}\n")

    for p in PLANTED:
        ds = result["caught"].get(p.id)
        scope = p.location or "chain-wide"
        if ds:
            d = ds[0]
            where = d.location or "chain-wide"
            print(f"  CAUGHT  {p.id}  [{scope}]")
            print(f"          -> {d.kind} @ {where}: {d.description[:100]}")
        else:
            print(f"  MISSED  {p.id}  [{scope}]")

    if result["consistent"]:
        print(f"\nConsistent extra detections (same events seen at other scopes — OK):")
        for d, pid in result["consistent"]:
            where = d.location or "chain-wide"
            print(f"  ~ {pid} also seen at {where} ({d.kind})")

    if result["false_positives"]:
        print(f"\nFALSE POSITIVES:")
        for d in result["false_positives"]:
            where = d.location or "chain-wide"
            print(f"  ! {d.kind} @ {where}: {d.description[:110]}")
    else:
        print(f"\nNo false positives: seasonal fades, weekly rhythm, and growth were "
              f"never flagged.")


if __name__ == "__main__":
    main()
