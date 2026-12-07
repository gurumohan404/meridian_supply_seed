import json
from pathlib import Path
import re

from challenge_05.db import fetch_all_chunks

GOLDEN_PATH = Path("challenge_05/outputs/golden_set.json")


def _topic_keywords(question: str) -> list[str]:
    q = question.lower()
    if "return" in q or "rma" in q or "refund" in q:
        return ["return", "rma", "refund"]
    if "bulk" in q or "volume" in q or "discount" in q or "12%" in q:
        return ["bulk", "volume", "discount"]
    if "sla" in q or "urgent" in q or "standard" in q or "shipping" in q or "delivery" in q:
        return ["sla", "shipping", "delivery", "order"]
    if "sku" in q or "ms-vlv" in q or "catalog" in q or "valve" in q or "gasket" in q:
        return ["catalog", "sku", "valve", "gasket"]
    if "conflict" in q or "disagree" in q or "legacy" in q or "revis" in q:
        return ["legacy", "revision", "return", "bulk"]
    return [w for w in re.findall(r"[a-z0-9\-]{3,}", q) if w not in {"what", "when", "where", "which", "does", "from", "with", "that", "this", "have", "your", "order"}]


def build_golden_set(output_path: Path = GOLDEN_PATH, target_count: int = 40) -> list[dict]:
    """
    Generate a 40-item golden evaluation set grounded in the ingested chunks
    so every item has concrete expected chunk_ids and citations.
    """
    chunks = fetch_all_chunks()
    if not chunks:
        raise RuntimeError("No chunks found in database. Run `ingest` first.")

    seed_questions = [
        ("What is the standard return window and RMA requirement for stocked items?", ["return", "rma"]),
        ("What restocking fee applies to standard returns or unopened items?", ["return", "rma"]),
        ("Which items are non-returnable under Meridian policy?", ["return", "rma"]),
        ("How many days does the legacy return bulletin mention versus the current policy?", ["return", "legacy"]),
        ("Where do the legacy return bulletin and current return policy conflict?", ["return", "legacy"]),
        ("What bulk volume discounts apply across order quantity tiers?", ["bulk", "volume", "discount"]),
        ("Which bulk pricing revision supersedes earlier bulk pricing rules and on what date?", ["bulk", "revision", "discount"]),
        ("How are bulk order discounts calculated for larger unit quantities?", ["bulk", "volume", "discount"]),
        ("What are the shipping and delivery SLA timelines for standard orders?", ["shipping", "delivery", "sla"]),
        ("How are urgent or expedited orders handled and prioritized?", ["urgent", "shipping", "sla"]),
        ("What happens when an order is partially shipped or backordered?", ["order", "shipping", "status"]),
        ("What is the policy on damaged goods or shipping discrepancies upon arrival?", ["complaint", "damage", "return"]),
        ("How is an RMA number requested and what must accompany a return shipment?", ["return", "rma"]),
        ("What credit or refund method is issued after a return is inspected?", ["return", "refund"]),
        ("What are the rules for special-order or custom-cut items?", ["return", "order", "custom"]),
        ("Which policy document has the newest effective date for bulk pricing?", ["bulk", "revision"]),
        ("What are the exact numbers in the bulk discount table?", ["bulk", "discount"]),
        ("What are the exact SLA or tier numbers in the shipping or order policy table?", ["shipping", "sla", "order"]),
        ("How do the two policy documents disagree on return windows or pricing terms?", ["legacy", "revision", "return", "bulk"]),
        ("What details or catalog entry exist for SKU MS-VLV-0200?", ["catalog", "sku", "valve"]),
    ]

    items: list[dict] = []
    for idx in range(target_count):
        if idx < len(seed_questions):
            q, kws = seed_questions[idx]
        else:
            src_chunk = chunks[idx % len(chunks)]
            sec = src_chunk["section"]
            doc = src_chunk["source_file"]
            q = f"In {doc} under '{sec}', what policy rule or detail is specified?"
            kws = _topic_keywords(f"{doc} {sec} {src_chunk['content'][:120]}")

        matched = [
            c for c in chunks
            if any(k in f"{c['source_file']} {c['section']} {c['content']}".lower() for k in kws)
        ]
        if not matched:
            matched = [chunks[idx % len(chunks)]]

        # Prefer latest effective_date chunk first among matches
        matched_sorted = sorted(matched, key=lambda c: c.get("effective_date", ""), reverse=True)
        expected_ids = [c["chunk_id"] for c in matched_sorted[:2]]
        expected_cits = [c["citation"] for c in matched_sorted[:2]]

        items.append(
            {
                "id": f"q{idx+1:02d}",
                "question": q,
                "expected_chunk_ids": expected_ids,
                "expected_citations": expected_cits,
            }
        )

    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(json.dumps(items, indent=2), encoding="utf-8")
    print(f"Wrote {len(items)} golden questions to {output_path}")
    return items


def load_golden_set(path: Path = GOLDEN_PATH) -> list[dict]:
    if not path.exists():
        raise FileNotFoundError(f"Golden set not found: {path}. Run `golden` first.")
    return json.loads(path.read_text(encoding="utf-8"))
