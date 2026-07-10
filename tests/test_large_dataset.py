"""Stress-test suite: location-aware detection on data/sales_large.csv, keyed to
data/ANOMALIES_LARGE_ANSWER_KEY.md.

Every planted anomaly must be caught at its exact scope (correct location attribution,
or chain-wide for chain-wide events), and nothing else may be flagged: seasonal fades,
per-location weekly rhythm, and the growth trend are all normal.

Run with:  pytest
For the human-readable score + timings:  python tests/validate_large.py
"""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from validate_large import CSV, PLANTED, SEASONAL_PRODUCTS, run_validation  # noqa: E402


@pytest.fixture(scope="module")
def result():
    if not CSV.exists():
        pytest.skip("data/sales_large.csv not generated — run "
                    "`python src/generate_large_dataset.py` first")
    return run_validation()


def test_all_planted_anomalies_caught_with_correct_attribution(result):
    missed = [p.id for p in result["missed"]]
    assert not missed, f"missed planted anomalies: {missed}"
    assert len(result["caught"]) == len(PLANTED) == 8


def test_zero_false_positives(result):
    fps = [f"{d.kind} @ {d.location or 'chain-wide'} "
           f"({d.product or 'all'}, {d.start}..{d.end})"
           for d in result["false_positives"]]
    assert not fps, f"unexpected detections: {fps}"


def test_single_location_anomalies_attributed_to_their_location(result):
    """The events isolated to one location must carry that location, not chain-wide."""
    for p in PLANTED:
        if p.location is None:
            continue
        locations = {d.location for d in result["caught"][p.id]}
        assert p.location in locations, \
            f"{p.id}: caught at {locations}, expected attribution to {p.location}"


def test_seasonal_products_never_flagged_as_declines(result):
    """Cold drinks fading every winter, soups fading every summer, and December retail
    spikes fading in January are normal seasonality — never structural declines."""
    offenders = {d.product for d in result["detections"]
                 if d.kind == "product_decline" and d.product in SEASONAL_PRODUCTS}
    assert not offenders, f"seasonal fade misread as decline: {offenders}"


def test_suburb_only_decline_not_flagged_chain_wide(result):
    """The Suburb-only sandwich decline moves the chain total ~25% — below the
    structural-drop threshold. Chain-wide detection staying silent on it proves the
    per-location pass is what caught it (real attribution, not an echo)."""
    chain_declines = {d.product for d in result["detections"]
                      if d.kind == "product_decline" and d.location is None}
    assert "Breakfast Sandwich" not in chain_declines
