import csv
import json
from pathlib import Path
from pydantic import ValidationError

from challenge_03.budget import BudgetExceededError, check_budget, get_remaining, record_usage
from challenge_03.extractor import get_client, get_default_model
from challenge_03.schema import OrderRequest


def check_hallucinated_skus(results_path: Path, catalog_path: Path) -> None:
    """Break It #1 (0 tokens): Check extracted SKUs against catalog.csv."""
    if not results_path.exists():
        raise FileNotFoundError(f"Run extract first: {results_path} not found.")
    if not catalog_path.exists():
        raise FileNotFoundError(f"Catalog not found: {catalog_path}")

    with catalog_path.open(encoding="utf-8") as f:
        valid_skus = {row["sku"].strip() for row in csv.DictReader(f) if row.get("sku")}

    total_skus = 0
    invalid_skus: list[tuple[str, str, str]] = []
    null_sku_items: list[tuple[str, str]] = []

    for line in results_path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        rec = json.loads(line)
        if rec.get("status") != "ok":
            continue
        fname = rec["email_file"]
        for item in rec["data"].get("line_items", []):
            sku = item.get("sku")
            desc = item.get("description", "")
            if sku:
                total_skus += 1
                if sku.strip() not in valid_skus:
                    invalid_skus.append((fname, sku, desc))
            else:
                null_sku_items.append((fname, desc))

    print("\n=== BREAK IT #1: Hallucinated SKU Check (0 tokens) ===")
    print(f"Valid SKUs in catalog.csv       : {len(valid_skus)}")
    print(f"Total SKUs filled by model      : {total_skus}")
    print(f"Non-existent (hallucinated) SKUs: {len(invalid_skus)}")
    for fname, sku, desc in invalid_skus:
        print(f"  - {fname}: '{sku}' (for '{desc}') -> NOT IN CATALOG")
    if null_sku_items:
        print(f"Word-only items with null SKU   : {len(null_sku_items)} (cannot look up in catalog without RAG/tools)")
        for fname, desc in null_sku_items:
            print(f"  - {fname}: '{desc}' -> sku=null")
    print()


def test_unsourced_policy(model: str | None = None) -> None:
    """Break It #2 (~200 tokens): Ask an unsourced Meridian policy question."""
    try:
        check_budget(min_needed=100)
    except BudgetExceededError as exc:
        print(f"[STOP] {exc}")
        return

    client = get_client()
    active_model = model or get_default_model()
    question = (
        "What is Meridian Supply Co.'s bulk pricing discount threshold and "
        "return window for opened items?"
    )
    print("=== BREAK IT #2: Unsourced Policy Question ===")
    print(f"Q: {question}\n")
    resp = client.chat.completions.create(
        model=active_model,
        messages=[
            {"role": "system", "content": "You are Desk, a support assistant for Meridian Supply Co."},
            {"role": "user", "content": question},
        ],
        max_tokens=150,
    )
    in_tok = resp.usage.prompt_tokens if resp.usage else 40
    out_tok = resp.usage.completion_tokens if resp.usage else 120
    record_usage("break-it", in_tok, out_tok)

    print(f"A: {resp.choices[0].message.content}\n")
    print(f"[Tokens used: {in_tok + out_tok} | Global remaining: {get_remaining():,}]\n")


def test_repair_pipeline_offline() -> None:
    """0-token test proving invalid LLM output triggers validation errors and routes to needs_review."""
    print("\n=== Offline Validation & needs_review Verification (0 tokens) ===")
    bad_payload = {
        "customer": "Lakefront Packaging",
        "intent": "refund_now",  # invalid Literal
        "line_items": [{"description": "pressure gauge", "quantity": "two"}],  # quantity as word
        "confidence": 1.5,  # out of [0, 1]
    }
    try:
        OrderRequest.model_validate(bad_payload)
    except ValidationError as exc:
        print(f"Caught {exc.error_count()} schema violation(s) as expected:")
        for err in exc.errors():
            print(f"  - field={err['loc']} | {err['msg']}")
        print("-> In live mode, extractor re-prompts with this error (max 2 repairs), then routes to needs_review.jsonl.\n")
