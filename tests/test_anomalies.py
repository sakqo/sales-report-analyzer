"""Anomaly-detection tests, keyed to data/ANOMALIES_ANSWER_KEY.md.

Two guarantees, enforced together:
  * all four injected anomalies are caught, and
  * nothing else is (zero false positives) — in particular, Cold Brew's winter
    seasonal fade must never be reported as a structural decline.

The suite runs against the committed data/sales_2025.csv (the generator is seeded, so
it is reproducible). Run with:  pytest
"""

import sys
from datetime import date
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
import analytics  # noqa: E402

CSV = ROOT / "data" / "sales_2025.csv"

# --- Answer key (see data/ANOMALIES_ANSWER_KEY.md) ------------------------------------
#  1. Pipe-burst closure ...... daily_dip,        2025-03-10 .. 2025-03-14
#  2. Viral spike ............. daily_spike,      2025-05-17
#  3. Latte pricing glitch .... revenue_per_unit, Latte, 2025-08-04 .. 2025-08-10
#  4. Muffin silent decline ... product_decline,  Blueberry Muffin, from 2025-10-01
# Cold Brew's summer→winter fade is NORMAL seasonality and must never be flagged.


@pytest.fixture(scope="module")
def rows():
    return analytics.load_rows(CSV)


@pytest.fixture(scope="module")
def all_weeks(rows):
    return sorted({analytics.week_start(r.day) for r in rows})


def _anomalies_in_week(rows, monday: str):
    ctx = analytics.build_week_context(rows, reporting_week=date.fromisoformat(monday))
    return ctx["anomalies_in_week"]


# --- All four anomalies are caught ----------------------------------------------------

def test_closure_detected(rows):
    """The 5-day closure surfaces as a merged daily-dip span for its week."""
    dips = [a for a in _anomalies_in_week(rows, "2025-03-10") if a["kind"] == "daily_dip"]
    assert dips, "March closure not detected"
    assert dips[0]["start"] == "2025-03-10" and dips[0]["end"] == "2025-03-14"


def test_viral_spike_detected(rows):
    """The single-day May 17 spike surfaces as a daily-spike anomaly."""
    spikes = [a for a in _anomalies_in_week(rows, "2025-05-12")
              if a["kind"] == "daily_spike" and a["start"] == "2025-05-17"]
    assert spikes, "May 17 spike not detected"


def test_latte_glitch_detected_as_data_error(rows):
    """The August glitch is caught as a revenue-per-unit (data) anomaly on Latte."""
    glitch = [a for a in _anomalies_in_week(rows, "2025-08-04")
              if a["kind"] == "revenue_per_unit" and a["product"] == "Latte"]
    assert glitch, "Latte pricing glitch not detected"


def test_muffin_decline_detected(rows):
    """The muffin decline is flagged in a reporting week after it starts."""
    dec = [a for a in _anomalies_in_week(rows, "2025-10-27")
           if a["kind"] == "product_decline" and a["product"] == "Blueberry Muffin"]
    assert dec, "muffin decline not detected"


def test_all_four_present_in_global_scan(rows):
    """Every answer-key anomaly is caught by the combined detectors somewhere."""
    daily = analytics.detect_daily_outliers(rows)
    rpu = analytics.detect_revenue_per_unit_outliers(rows)
    decl = analytics.detect_product_declines(rows)
    assert any(a.kind == "daily_dip" and a.start <= date(2025, 3, 12) <= a.end for a in daily)
    assert any(a.kind == "daily_spike" and a.start <= date(2025, 5, 17) <= a.end for a in daily)
    assert any(a.product == "Latte" for a in rpu)
    assert any(a.product == "Blueberry Muffin" for a in decl)


# --- Regression guards for the two bugs the answer-key check found --------------------

def test_muffin_decline_still_caught_months_later(rows):
    """Bug #1: a recent-vs-prior window normalized the decline away by December.
    Anchored at the dataset end (late Dec), the decline must still be caught."""
    decl = analytics.detect_product_declines(rows)  # as_of defaults to last week of data
    assert any(a.product == "Blueberry Muffin" for a in decl), \
        "long-running muffin decline lost when anchored at year end"


def test_cold_brew_winter_fade_never_flagged(rows, all_weeks):
    """Bug #2: Cold Brew's seasonal winter fade must not read as a structural decline,
    in any reporting week."""
    for w in all_weeks:
        decl = analytics.detect_product_declines(rows, as_of=w)
        assert not any(a.product == "Cold Brew" for a in decl), \
            f"Cold Brew seasonal fade false-flagged at report week {w}"


def test_no_false_positive_declines_in_any_week(rows, all_weeks):
    """Zero false positives: Blueberry Muffin is the ONLY genuine structural decline, so
    no other product may ever be flagged as declining — including the closure week, which
    zeroes every product for one week."""
    for w in all_weeks:
        decl = analytics.detect_product_declines(rows, as_of=w)
        offenders = {a.product for a in decl} - {"Blueberry Muffin"}
        assert not offenders, f"unexpected decline(s) {offenders} at report week {w}"
