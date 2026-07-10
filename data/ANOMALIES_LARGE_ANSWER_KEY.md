# Hidden anomalies — answer key for sales_large.csv

Spoilers. Eight events injected into `sales_large.csv` (3 locations x 30 products x
2024–2025) on top of the normal seasonal baseline. Detection should catch every one with
correct location attribution, and flag nothing else. Regenerate the dataset with
`python src/generate_large_dataset.py` (seeded, reproducible).

| # | Anomaly | Product | Location | Dates | Expected signature |
|---|---------|---------|----------|-------|--------------------|
| 1 | **Renovation closure** | all | Airport | 2024-02-05 → 2024-02-10 | 6 consecutive days of $0 revenue at Airport only. Chain total dips ~33%, not enough to flag chain-wide; must be caught as a `daily_dip` span attributed to Airport. |
| 2 | **Storm dip** | all | chain-wide | 2024-12-11 | One day at ~25% of normal at every location. `daily_dip` chain-wide (per-location echoes acceptable). Distinct shape from #1: deep but not zero, all locations at once. |
| 3 | **Pricing/data-entry error** | Scone | Downtown | 2024-11-04 → 2024-11-10 | Booked revenue x10 for one week at Downtown only; units normal. Revenue-per-unit reads ~$30 vs the usual ~$3. `revenue_per_unit` at Downtown. A data-quality bug, not real sales. |
| 4 | **Single-location structural decline** | Breakfast Sandwich | Suburb | from 2024-09-16, permanent | Units collapse to ~10% at Suburb only, never recover. `product_decline` at Suburb. Chain total for the product drops only ~25%, so it must NOT flag chain-wide; per-location detection is required. |
| 5 | **Chain-wide structural decline** | Chai Latte | all | from 2025-03-03, permanent | Units collapse to ~12% at every location (supplier lost). `product_decline` chain-wide (and at each location). |
| 6 | **Conference week** | all | Airport | 2025-04-14 → 2025-04-18 | Sustained x~2.2 demand for 5 weekdays at Airport only. `daily_spike` span at Airport. Different shape from #7: multi-day, single location. |
| 7 | **Citywide festival** | all | chain-wide | 2025-07-12 (Saturday) | One-day x~3.5 surge at every location. `daily_spike` chain-wide (per-location echoes acceptable). |
| 8 | **Zero-revenue glitch** | Croissant | Suburb | 2025-09-08 → 2025-09-12 | POS booked $0.00 revenue for 5 days while units sold look normal — the inverse of #3. Revenue-per-unit reads $0 vs the usual ~$3.25. `revenue_per_unit` at Suburb. |

Normal structure that must **not** be flagged:
- Cold drinks (Cold Brew, Iced Latte, Iced Tea, Lemonade, Frozen Mocha, Berry Smoothie)
  fading gradually every autumn and winter.
- Winter items (Hot Chocolate, Soup Cup, Mocha, Chai Latte pre-decline) fading in summer.
- Retail (Whole Bean Bag, Travel Mug) spiking each December and fading in January.
- Downtown's weekday-commuter rhythm, Suburb's weekend-heavy rhythm, Airport's flat week.
- The ~24% growth trend across the two years.
