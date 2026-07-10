"""Generate data/sales_large.csv — the stress-test dataset.

3 store locations x 30 products x 731 days (all of 2024 and 2025; 2024 is a leap year and
2024-01-01 is a Monday) = 65,790 rows. Columns: date, location, product, units_sold,
revenue. Standard library only; seeded, so the output is identical on every run.

Structure baked in, same style as generate_sample_data.py:
  * per-location traffic differences (Downtown > Airport > Suburb) and per-location
    weekly rhythm (Downtown is commuter/weekday-heavy, Airport is flat, Suburb is
    weekend-heavy),
  * per-product weekly rhythm and yearly cosine seasonality (cold drinks peak in summer,
    soups and cocoa in winter, retail gifts in December),
  * a gentle chain-wide growth trend across the two years,
  * multiplicative day-to-day noise.

Eight hidden anomalies are then layered on top — see data/ANOMALIES_LARGE_ANSWER_KEY.md.
Nothing in the CSV flags them.

Usage:
    python src/generate_large_dataset.py
"""

from __future__ import annotations

import csv
import math
import random
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path

SEED = 20240101
START = date(2024, 1, 1)   # a Monday
END = date(2025, 12, 31)
TOTAL_DAYS = (END - START).days  # 730; growth is linear over this span

OUTPUT_PATH = Path(__file__).resolve().parent.parent / "data" / "sales_large.csv"

# Business grows ~24% across the two years (applied linearly).
TOTAL_GROWTH = 0.24


@dataclass(frozen=True)
class Product:
    name: str
    price: float
    base_units: float     # avg units/day at Downtown scale, start of 2024
    weekend_factor: float
    peak_doy: int         # day-of-year where seasonality peaks
    season_amp: float     # 0..1 cosine amplitude (kept <= 0.5 so seasonal fades stay gradual)


PRODUCTS = [
    # Hot coffee / winter-leaning drinks
    Product("Espresso",              3.00, 70, 0.80,  20, 0.22),
    Product("Latte",                 4.50, 60, 0.85,  25, 0.28),
    Product("Cappuccino",            4.25, 45, 0.85,  20, 0.25),
    Product("Flat White",            4.75, 30, 0.85,  15, 0.22),
    Product("Americano",             3.50, 50, 0.80,  10, 0.20),
    Product("Mocha",                 4.95, 35, 0.95, 350, 0.35),
    Product("Chai Latte",            4.50, 28, 0.95, 340, 0.30),
    Product("Hot Chocolate",         3.75, 25, 1.05, 355, 0.50),
    Product("Drip Coffee",           2.50, 80, 0.80,  15, 0.15),
    # Cold / summer-leaning drinks
    Product("Cold Brew",             5.00, 40, 1.05, 200, 0.50),
    Product("Iced Latte",            4.75, 45, 1.00, 195, 0.50),
    Product("Iced Tea",              3.50, 30, 1.05, 190, 0.50),
    Product("Lemonade",              3.25, 25, 1.10, 185, 0.50),
    Product("Frozen Mocha",          5.50, 20, 1.10, 200, 0.50),
    Product("Berry Smoothie",        6.00, 22, 1.10, 190, 0.45),
    # Pastries
    Product("Croissant",             3.25, 45, 1.10,   1, 0.12),
    Product("Blueberry Muffin",      2.75, 35, 1.15,   5, 0.10),
    Product("Banana Bread",          3.00, 28, 1.10,  10, 0.10),
    Product("Cinnamon Roll",         3.75, 30, 1.20, 355, 0.20),
    Product("Scone",                 3.00, 22, 1.10,  20, 0.12),
    Product("Chocolate Chip Cookie", 2.25, 40, 1.15,   1, 0.08),
    Product("Bagel",                 2.50, 38, 1.05,  15, 0.10),
    # Food
    Product("Breakfast Sandwich",    6.50, 35, 1.15,  20, 0.12),
    Product("Avocado Toast",         8.00, 25, 1.25, 150, 0.18),
    Product("Turkey Panini",         9.00, 22, 1.10,  30, 0.10),
    Product("Caprese Sandwich",      8.50, 18, 1.10, 170, 0.25),
    Product("Soup Cup",              5.50, 15, 1.00, 350, 0.50),
    Product("Granola Parfait",       5.00, 18, 1.10, 160, 0.20),
    # Retail (December gifting spike)
    Product("Whole Bean Bag",       14.00,  8, 1.30, 352, 0.50),
    Product("Travel Mug",           18.00,  4, 1.30, 350, 0.48),
]

# location -> (traffic multiplier, weekend modifier applied on Sat/Sun on top of the
# product's own weekend factor). Downtown is commuter-heavy, Airport steady, Suburb
# weekend-heavy.
LOCATIONS = {
    "Downtown": (1.00, 0.85),
    "Airport":  (0.80, 1.05),
    "Suburb":   (0.65, 1.25),
}


def _seasonal(product: Product, day: date) -> float:
    doy = (day - date(day.year, 1, 1)).days + 1
    phase = 2 * math.pi * (doy - product.peak_doy) / 365.0
    return 1.0 + product.season_amp * math.cos(phase)


def _growth(day: date) -> float:
    return 1.0 + TOTAL_GROWTH * ((day - START).days / TOTAL_DAYS)


def _clean_units(product: Product, loc: str, day: date, rng: random.Random) -> int:
    traffic, weekend_mod = LOCATIONS[loc]
    base = product.base_units * traffic
    if day.weekday() >= 5:
        base *= product.weekend_factor * weekend_mod
    base *= _seasonal(product, day)
    base *= _growth(day)
    base *= rng.gauss(1.0, 0.12)
    return max(0, round(base))


def _revenue(units: int, price: float, rng: random.Random) -> float:
    return round(units * price * rng.gauss(1.0, 0.02), 2)


# --- Hidden anomalies (see data/ANOMALIES_LARGE_ANSWER_KEY.md) --------------------------

CLOSURE_LOC = "Airport"
CLOSURE_START, CLOSURE_END = date(2024, 2, 5), date(2024, 2, 10)

STORM_DAY = date(2024, 12, 11)               # chain-wide one-day partial dip (x0.25)

PRICE_GLITCH_LOC, PRICE_GLITCH_PRODUCT = "Downtown", "Scone"
PRICE_GLITCH_START, PRICE_GLITCH_END = date(2024, 11, 4), date(2024, 11, 10)

SUBURB_DECLINE_PRODUCT = "Breakfast Sandwich"
SUBURB_DECLINE_START = date(2024, 9, 16)     # Suburb only, x0.10, permanent

CHAIN_DECLINE_PRODUCT = "Chai Latte"
CHAIN_DECLINE_START = date(2025, 3, 3)       # all locations, x0.12, permanent

CONF_LOC = "Airport"                          # conference week, sustained x~2.2 spike
CONF_START, CONF_END = date(2025, 4, 14), date(2025, 4, 18)

FESTIVAL_DAY = date(2025, 7, 12)              # citywide festival, all locations x~3.5

ZERO_REV_LOC, ZERO_REV_PRODUCT = "Suburb", "Croissant"
ZERO_REV_START, ZERO_REV_END = date(2025, 9, 8), date(2025, 9, 12)  # revenue booked $0


def _apply_anomalies(loc: str, product: Product, day: date, units: int, revenue: float,
                     rng: random.Random) -> tuple[int, float]:
    # 1) Airport renovation closure — zero trumps everything at that location.
    if loc == CLOSURE_LOC and CLOSURE_START <= day <= CLOSURE_END:
        return 0, 0.0

    # 2) Structural product declines (units move; revenue follows).
    if product.name == CHAIN_DECLINE_PRODUCT and day >= CHAIN_DECLINE_START:
        units = max(0, round(units * 0.12))
        revenue = _revenue(units, product.price, rng)
    if loc == "Suburb" and product.name == SUBURB_DECLINE_PRODUCT and day >= SUBURB_DECLINE_START:
        units = max(0, round(units * 0.10))
        revenue = _revenue(units, product.price, rng)

    # 3) Day-level demand events (units move; revenue follows).
    if day == FESTIVAL_DAY:
        units = round(units * rng.uniform(3.2, 3.8))
        revenue = _revenue(units, product.price, rng)
    if day == STORM_DAY:
        units = round(units * 0.25)
        revenue = _revenue(units, product.price, rng)
    if loc == CONF_LOC and CONF_START <= day <= CONF_END:
        units = round(units * rng.uniform(2.0, 2.4))
        revenue = _revenue(units, product.price, rng)

    # 4) Revenue-only data errors (units look normal; booked revenue is wrong).
    if (loc == PRICE_GLITCH_LOC and product.name == PRICE_GLITCH_PRODUCT
            and PRICE_GLITCH_START <= day <= PRICE_GLITCH_END):
        revenue = round(revenue * 10, 2)
    if (loc == ZERO_REV_LOC and product.name == ZERO_REV_PRODUCT
            and ZERO_REV_START <= day <= ZERO_REV_END):
        revenue = 0.0

    return units, revenue


def generate_rows(rng: random.Random):
    day = START
    while day <= END:
        for loc in LOCATIONS:
            for product in PRODUCTS:
                units = _clean_units(product, loc, day, rng)
                revenue = _revenue(units, product.price, rng)
                units, revenue = _apply_anomalies(loc, product, day, units, revenue, rng)
                yield {
                    "date": day.isoformat(),
                    "location": loc,
                    "product": product.name,
                    "units_sold": units,
                    "revenue": f"{revenue:.2f}",
                }
        day += timedelta(days=1)


def main() -> None:
    rng = random.Random(SEED)
    OUTPUT_PATH.parent.mkdir(parents=True, exist_ok=True)

    with OUTPUT_PATH.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(
            f, fieldnames=["date", "location", "product", "units_sold", "revenue"])
        writer.writeheader()
        count = 0
        total = 0.0
        for row in generate_rows(rng):
            writer.writerow(row)
            count += 1
            total += float(row["revenue"])

    days = (END - START).days + 1
    print(f"Wrote {count:,} rows to {OUTPUT_PATH}")
    print(f"  {len(LOCATIONS)} locations x {len(PRODUCTS)} products x {days} days")
    print(f"  Total recorded revenue: ${total:,.2f}")


if __name__ == "__main__":
    main()
