"""Generate a year of realistic daily sales data for a fictional café, "Bean & Leaf".

Runs on the Python standard library alone. Writes one row per product per day for
all of 2025 to ``data/sales_2025.csv`` with columns:

    date, product, units_sold, revenue

The data is built from a base level per product, modulated by:
  * a weekly rhythm (weekday commuter traffic vs. weekends),
  * yearly seasonality (cold drinks in summer, hot drinks in winter, gift bags in Dec),
  * a gentle upward growth trend over the year,
  * multiplicative day-to-day noise.

Four anomalies are then injected on top (see ANOMALIES below). They are intentionally
"hidden" — nothing in the CSV flags them — so a downstream analysis can rediscover them.

Usage:
    python src/generate_sample_data.py
"""

from __future__ import annotations

import csv
import math
import random
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path

# Deterministic output so the CSV is identical on every run.
SEED = 20250707
YEAR = 2025

OUTPUT_PATH = Path(__file__).resolve().parent.parent / "data" / "sales_2025.csv"


@dataclass(frozen=True)
class Product:
    name: str
    price: float          # nominal unit price in USD
    base_units: float     # average units/day at the start of the year
    weekend_factor: float # multiplier applied on Sat/Sun
    # Yearly seasonality is a cosine peaking on `peak_doy` with strength `season_amp`.
    # season_amp = 0 means flat across the year.
    peak_doy: int         # day-of-year where this product peaks (1-365)
    season_amp: float     # 0..1 seasonal swing amplitude


# Six products with distinct, believable seasonal personalities.
PRODUCTS = [
    # Commuter staples: busier on weekdays, mild winter lift.
    Product("Espresso",      price=3.00,  base_units=120, weekend_factor=0.75, peak_doy=15,  season_amp=0.25),
    Product("Latte",         price=4.50,  base_units=95,  weekend_factor=0.85, peak_doy=20,  season_amp=0.30),
    Product("Croissant",     price=3.25,  base_units=70,  weekend_factor=1.10, peak_doy=1,   season_amp=0.15),
    Product("Blueberry Muffin", price=2.75, base_units=55, weekend_factor=1.15, peak_doy=1,  season_amp=0.10),
    # Summer driven cold drink.
    Product("Cold Brew",     price=5.00,  base_units=60,  weekend_factor=1.05, peak_doy=200, season_amp=0.70),
    # Retail gift item: big December holiday spike, weekend shoppers.
    Product("Whole Bean Bag", price=14.00, base_units=18, weekend_factor=1.30, peak_doy=350, season_amp=0.65),
]

# Business grows ~20% over the course of the year (applied linearly).
ANNUAL_GROWTH = 0.20


@dataclass(frozen=True)
class Anomaly:
    """A hidden event layered on top of the baseline data.

    `apply` receives the "clean" units and revenue for a given (date, product) and
    returns possibly-modified (units, revenue). Most days pass through unchanged.
    """
    label: str
    start: date
    end: date
    def applies_on(self, day: date) -> bool:
        return self.start <= day <= self.end


def _days_in_year(year: int):
    d = date(year, 1, 1)
    while d.year == year:
        yield d
        d += timedelta(days=1)


def _day_of_year(day: date) -> int:
    return (day - date(day.year, 1, 1)).days + 1


def _seasonal_factor(product: Product, day: date) -> float:
    """Cosine seasonality in [1 - amp, 1 + amp], peaking on product.peak_doy."""
    doy = _day_of_year(day)
    # cos == 1 at the peak day, wraps smoothly over 365 days.
    phase = 2 * math.pi * (doy - product.peak_doy) / 365.0
    return 1.0 + product.season_amp * math.cos(phase)


def _weekly_factor(product: Product, day: date) -> float:
    # Monday=0 .. Sunday=6
    return product.weekend_factor if day.weekday() >= 5 else 1.0


def _growth_factor(day: date) -> float:
    frac = (_day_of_year(day) - 1) / 364.0
    return 1.0 + ANNUAL_GROWTH * frac


def _clean_units(product: Product, day: date, rng: random.Random) -> int:
    base = product.base_units
    base *= _weekly_factor(product, day)
    base *= _seasonal_factor(product, day)
    base *= _growth_factor(day)
    # Multiplicative noise: mostly within ~+/-15%.
    base *= rng.gauss(1.0, 0.12)
    return max(0, round(base))


# --- Hidden anomalies -----------------------------------------------------------------
# Dates chosen to be discoverable but not obvious. See data/ANOMALIES_ANSWER_KEY.md.

# 1) Multi-day closure: a burst pipe shuts the shop for 5 days in mid-March.
CLOSURE = Anomaly("March pipe burst closure", date(YEAR, 3, 10), date(YEAR, 3, 14))
# 2) One-day viral spike: a local festival + a viral post on a single Saturday in May.
SPIKE_DAY = date(YEAR, 5, 17)
# 3) Pricing/data-entry error: for one week in August, Latte revenue is booked at 10x
#    (a stray decimal in the POS export) while units look normal.
PRICE_GLITCH = Anomaly("August Latte pricing glitch", date(YEAR, 8, 4), date(YEAR, 8, 10))
# 4) Silent product decline: Blueberry Muffin supplier problem — sales collapse to a
#    trickle from Oct 1 onward and never recover.
MUFFIN_DECLINE_START = date(YEAR, 10, 1)


def _apply_anomalies(product: Product, day: date, units: int, revenue: float,
                     rng: random.Random) -> tuple[int, float]:
    # 1) Closure — everything drops to zero.
    if CLOSURE.applies_on(day):
        return 0, 0.0

    # 2) Viral spike — a big surge across the whole menu on one day.
    if day == SPIKE_DAY:
        mult = rng.uniform(3.2, 4.0)
        units = round(units * mult)
        revenue = round(units * product.price * rng.gauss(1.0, 0.03), 2)
        return units, revenue

    # 3) Latte pricing glitch — units normal, revenue inflated 10x for that week.
    if product.name == "Latte" and PRICE_GLITCH.applies_on(day):
        return units, round(revenue * 10, 2)

    # 4) Muffin decline — collapses to a trickle from Oct 1.
    if product.name == "Blueberry Muffin" and day >= MUFFIN_DECLINE_START:
        units = max(0, round(units * 0.08))
        revenue = round(units * product.price * rng.gauss(1.0, 0.02), 2)
        return units, revenue

    return units, revenue


def generate_rows(rng: random.Random):
    for day in _days_in_year(YEAR):
        for product in PRODUCTS:
            units = _clean_units(product, day, rng)
            # Revenue tracks units at the nominal price with tiny per-day variation
            # (small discounts / rounding), before anomalies are layered on.
            revenue = round(units * product.price * rng.gauss(1.0, 0.02), 2)
            units, revenue = _apply_anomalies(product, day, units, revenue, rng)
            yield {
                "date": day.isoformat(),
                "product": product.name,
                "units_sold": units,
                "revenue": f"{revenue:.2f}",
            }


def main() -> None:
    rng = random.Random(SEED)
    OUTPUT_PATH.parent.mkdir(parents=True, exist_ok=True)

    rows = list(generate_rows(rng))
    with OUTPUT_PATH.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=["date", "product", "units_sold", "revenue"])
        writer.writeheader()
        writer.writerows(rows)

    total_revenue = sum(float(r["revenue"]) for r in rows)
    print(f"Wrote {len(rows):,} rows to {OUTPUT_PATH}")
    print(f"  {YEAR}: {len(PRODUCTS)} products x 365 days")
    print(f"  Total recorded revenue: ${total_revenue:,.2f}")


if __name__ == "__main__":
    main()
