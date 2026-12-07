---
name: delay-apology
description: Draft a customer delay apology citing live order delay, SKU stock ETA, and policy rules.
---
# Delay Apology Skill
1. Look up the order (`get_order`) and check stock for its SKU (`check_stock`).
2. Cite a relevant policy reference (e.g. `[03_shipping_and_delivery.md#1]` or `[10_backorder_policy.md#1]`).
3. Save an email draft (`draft_email`) referencing the exact `order_id` and customer details; do not send external mail.
