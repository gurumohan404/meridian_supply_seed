# Meridian Supply Co — Synthetic Seed Dataset

All entities, customers, orders, emails, addresses, prices, and policies are fictional and generated for testing.

## Files
- `catalog.csv`: 200 industrial supply products, SKU/name/category/unit_price/stock/specs.
- `orders.db`: SQLite database with `orders` table and 500 orders. `line_items` is JSON text containing SKU, product, quantity, unit price, and line total.
- `pricing_mismatches.csv`: planted list of 10 order-line prices that intentionally disagree with `catalog.csv`; intended for Challenge 12.
- `policies/`: 14 Markdown policy documents. Includes two pricing tables and explicitly dated revisions/contradictions.
- `emails/`: 30 customer email messages in `.eml`-style text files. Several include multiple intents or product descriptions without SKUs.

## Intentional policy conflicts
- `05_bulk_pricing.md` is effective 2025-01-10 and uses 10/50/100 quantity thresholds.
- `13_bulk_pricing_revision.md` is effective 2026-07-01 and uses 20/50/150 thresholds. It explicitly supersedes the older schedule for orders placed on or after that date.
- `14_return_window_legacy.md` contains a 45-day historical return window, marked archived and replaced by the current 30-day policy.

## Database quick start
```sql
SELECT id, customer, status, order_date, total FROM orders LIMIT 10;
```
SQLite `line_items` JSON is stored as text; parse it with Python's `json.loads()` or SQLite JSON functions if enabled.

## Data notes
- IDs use `MS-10422` onward.
- Product SKUs follow `MS-{category code}-{sequence}` (e.g. `MS-VLV-0200`).
- Some order prices vary from catalog due to synthetic discounts; exactly 10 lines are intentionally planted as larger catalog mismatches and listed in `pricing_mismatches.csv`.