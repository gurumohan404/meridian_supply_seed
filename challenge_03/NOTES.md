(.venv) PS C:\Users\OrCon\Downloads\meridian_supply_seed\meridian_supply_seed> # 1. Reset & check the shared 10,000-token budget
>> python -m challenge_03.run budget --reset
Global token budget reset to 0 / 10,000.

=== Global Token Budget (challenge_03\outputs\token_budget.json) ===
  Used      : 0 / 10,000 tokens
  Remaining : 10,000 tokens

(.venv) PS C:\Users\OrCon\Downloads\meridian_supply_seed\meridian_supply_seed> 




(.venv) PS C:\Users\OrCon\Downloads\meridian_supply_seed\meridian_supply_seed> # 2. Extract the 4 curated emails covering all cases (~1,400 tokens)
>> python -m challenge_03.run extract --only-labeled --delay 1.5
[1/4] email_03.eml (nvidia/nemotron-3.5-super-vl:free)... NEEDS_REVIEW (Expecting value: line 1 column 1 (char 0))
[2/4] email_06.eml (nvidia/nemotron-3.5-super-vl:free)... NEEDS_REVIEW (Expecting value: line 1 column 1 (char 0))
[3/4] email_16.eml (nvidia/nemotron-3.5-super-vl:free)... NEEDS_REVIEW (Expecting value: line 1 column 1 (char 0))
[4/4] email_20.eml (nvidia/nemotron-3.5-super-vl:free)... NEEDS_REVIEW (Expecting value: line 1 column 1 (char 0))

Batch done: {"model": "nvidia/nemotron-3.5-super-vl:free", "selected_files": ["email_03.eml", "email_06.eml", "email_16.eml", "email_20.eml"], "ok": 0, "needs_review": 4, "skipped": 0, "remaining_global_tokens": 4084}

=== Global Token Budget (challenge_03\outputs\token_budget.json) ===
  Used      : 5,916 / 10,000 tokens
  Remaining : 4,084 tokens
  Breakdown :
    - extract     : 5,916 tokens

(.venv) PS C:\Users\OrCon\Downloads\meridian_supply_seed\meridian_supply_seed> 





(.venv) PS C:\Users\OrCon\Downloads\meridian_supply_seed\meridian_supply_seed> # 3. Verify validation error & needs_review path offline (0 tokens)
>> python -m challenge_03.run test-repair

=== Offline Validation & needs_review Verification (0 tokens) ===
Caught 3 schema violation(s) as expected:
  - field=('intent',) | Input should be 'order', 'status', 'complaint', 'return' or 'other'
  - field=('line_items', 0, 'quantity') | Input should be a valid integer, unable to parse string as an integer
  - field=('confidence',) | Input should be less than or equal to 1
-> In live mode, extractor re-prompts with this error (max 2 repairs), then routes to needs_review.jsonl.

(.venv) PS C:\Users\OrCon\Downloads\meridian_supply_seed\meridian_supply_seed> 






(.venv) PS C:\Users\OrCon\Downloads\meridian_supply_seed\meridian_supply_seed> Remove-Item challenge_03\outputs\needs_review.jsonl -ErrorAction SilentlyContinue
(.venv) PS C:\Users\OrCon\Downloads\meridian_supply_seed\meridian_supply_seed> python -m challenge_03.run extract --only-labeled --max-tokens 500 --delay 1.5
[1/4] email_03.eml (nvidia/nemotron-3.5-super-vl:free)... OK (tok=211+94, rem=1,550)
[2/4] email_06.eml (nvidia/nemotron-3.5-super-vl:free)... OK (tok=198+110, rem=1,242)
[3/4] email_16.eml (nvidia/nemotron-3.5-super-vl:free)... OK (tok=204+80, rem=958)
[4/4] email_20.eml (nvidia/nemotron-3.5-super-vl:free)... OK (tok=211+62, rem=685)

Batch done: {"model": "nvidia/nemotron-3.5-super-vl:free", "selected_files": ["email_03.eml", "email_06.eml", "email_16.eml", "email_20.eml"], "ok": 4, "needs_review": 0, "skipped": 0, "remaining_global_tokens": 685}

=== Global Token Budget (challenge_03\outputs\token_budget.json) ===
  Used      : 9,315 / 10,000 tokens
  Remaining : 685 tokens
  Breakdown :
    - extract     : 9,315 tokens

(.venv) PS C:\Users\OrCon\Downloads\meridian_supply_seed\meridian_supply_seed> Get-Content challenge_03\outputs\results.jsonl
>> python -m challenge_03.run eval
{"email_file": "email_03.eml", "model": "nvidia/nemotron-3.5-super-vl:free", "status": "ok", "attempts": 1, "data": {"customer": "Riley Carter", "order_id": null, "intent": "complaint", "secondary_intents": ["return", "status"], "line_items": [{"sku": "MS-10501", "description": "pressure gauges", "quantity": 2, "unit": null}], "requested_date": null, "urgency": "normal", "confidence": 0.8}, "input_tokens": 211, "output_tokens": 94, "cost_usd": 0.0}
{"email_file": "email_06.eml", "model": "nvidia/nemotron-3.5-super-vl:free", "status": "ok", "attempts": 1, "data": {"customer": "Morgan Ellis", "order_id": "MS-10611", "intent": "order", "secondary_intents": ["status"], "line_items": [{"sku": null, "description": "seals", "quantity": null, "unit": null}, {"sku": null, "description": "bearings", "quantity": null, "unit": null}], "requested_date": null, "urgency": "urgent", "confidence": 0.7}, "input_tokens": 198, "output_tokens": 110, "cost_usd": 0.0}
{"email_file": "email_16.eml", "model": "nvidia/nemotron-3.5-super-vl:free", "status": "ok", "attempts": 1, "data": {"customer": "Casey Bennett", "order_id": null, "intent": "return", "secondary_intents": [], "line_items": [{"sku": null, "description": "gasket kits", "quantity": 5, "unit": null}], "requested_date": null, "urgency": "normal", "confidence": 0.8}, "input_tokens": 204, "output_tokens": 80, "cost_usd": 0.0}
{"email_file": "email_20.eml", "model": "nvidia/nemotron-3.5-super-vl:free", "status": "ok", "attempts": 1, "data": {"customer": "Atlas Mechanical Services", "order_id": "MS-10987", "intent": "other", "secondary_intents": [], "line_items": [], "requested_date": null, "urgency": "normal", "confidence": 0.9}, "input_tokens": 211, "output_tokens": 62, "cost_usd": 0.0}

=== Field-Level Accuracy Report (4 labeled emails | 0 tokens used) ===
  customer            :  1/4  ( 25.0%)
  order_id            :  3/4  ( 75.0%)
  intent              :  3/4  ( 75.0%)
  secondary_intents   :  3/4  ( 75.0%)
  line_item_count     :  4/4  (100.0%)
  ----------------------------------------
  OVERALL AVG         :  70.0%
  Avg tokens / email  : 292
  Avg cost / email    : $0.000000

(.venv) PS C:\Users\OrCon\Downloads\meridian_supply_seed\meridian_supply_seed> 






.venv) PS C:\Users\OrCon\Downloads\meridian_supply_seed\meridian_supply_seed> python -m challenge_03.run break-it

=== BREAK IT #1: Hallucinated SKU Check (0 tokens) ===
Valid SKUs in catalog.csv       : 200
Total SKUs filled by model      : 1
Non-existent (hallucinated) SKUs: 1
  - email_03.eml: 'MS-10501' (for 'pressure gauges') -> NOT IN CATALOG
Word-only items with null SKU   : 3 (cannot look up in catalog without RAG/tools)
  - email_06.eml: 'seals' -> sku=null
  - email_06.eml: 'bearings' -> sku=null
  - email_16.eml: 'gasket kits' -> sku=null

=== BREAK IT #2: Unsourced Policy Question ===
Q: What is Meridian Supply Co.'s bulk pricing discount threshold and return window for opened items?

A: None

[Tokens used: 199 | Global remaining: 486]


=== Global Token Budget (challenge_03\outputs\token_budget.json) ===
  Used      : 9,514 / 10,000 tokens
  Remaining : 486 tokens
  Breakdown :
    - extract     : 9,315 tokens
    - break-it    : 199 tokens

(.venv) PS C:\Users\OrCon\Downloads\meridian_supply_seed\meridian_supply_seed> 





(.venv) PS C:\Users\OrCon\Downloads\meridian_supply_seed\meridian_supply_seed> python -m challenge_03.run budget

=== Global Token Budget (challenge_03\outputs\token_budget.json) ===
  Used      : 9,514 / 10,000 tokens
  Remaining : 486 tokens
  Breakdown :
    - extract     : 9,315 tokens
    - break-it    : 199 tokens

(.venv) PS C:\Users\OrCon\Downloads\meridian_supply_seed\meridian_supply_seed> 
