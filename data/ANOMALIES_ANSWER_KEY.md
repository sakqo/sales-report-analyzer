# Hidden anomalies — answer key

Spoilers. These are the events injected into `sales_2025.csv` on top of the normal
seasonal baseline. The analysis step should be able to surface them without seeing this
file. Nothing in the CSV itself flags them.

1. **March pipe-burst closure — Mar 10–14, 2025.**
   A burst pipe shuts the shop for five straight days. Every product reads `0` units and
   `$0.00` revenue. Shows up as a sharp multi-day revenue dip to zero.

2. **Viral spike — Sat May 17, 2025.**
   A local festival plus a viral social post drive a single-day surge of ~3.2–4x across
   the entire menu. Shows up as a one-day revenue spike well outside the normal range.

3. **Latte pricing glitch — Aug 4–10, 2025.**
   A stray decimal in the POS export books Latte *revenue* at 10x for one week while
   units sold look normal. Shows up as an implausible revenue-per-unit for Latte that
   week (~$45/unit vs. the usual ~$4.50) — a data-quality anomaly, not real sales.

4. **Blueberry Muffin silent decline — from Oct 1, 2025 onward.**
   A supplier problem collapses muffin sales to ~8% of normal starting October 1, with no
   recovery for the rest of the year. Shows up as a sustained, product-specific drop
   rather than a one-off event.

Seasonal structure that is **normal**, not anomalous (don't flag these):
- Cold Brew climbing through summer and fading in winter.
- Whole Bean Bag spiking in December (holiday gifting).
- Weekends lower for Espresso/Latte, higher for pastries and bean bags.
- A gentle ~20% growth trend across the year.
