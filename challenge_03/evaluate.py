import json
from pathlib import Path


def _norm(val: str | None) -> str:
    return (val or "").strip().lower()


def evaluate_results(results_path: Path, gold_path: Path) -> dict:
    """0-token local accuracy report against gold_labels.json."""
    if not results_path.exists():
        raise FileNotFoundError(f"Results file not found: {results_path}")
    if not gold_path.exists():
        raise FileNotFoundError(f"Gold labels file not found: {gold_path}")

    preds: dict[str, dict] = {}
    for line in results_path.read_text(encoding="utf-8").splitlines():
        if line.strip():
            rec = json.loads(line)
            if rec.get("status") == "ok":
                preds[rec["email_file"]] = rec

    gold_entries = json.loads(gold_path.read_text(encoding="utf-8"))
    labeled = [g for g in gold_entries if g.get("intent") and g["intent"] != "TODO"]

    if not labeled:
        raise ValueError("No labeled entries found in gold_labels.json.")

    fields = ["customer", "order_id", "intent", "secondary_intents", "line_item_count"]
    correct = {f: 0 for f in fields}
    evaluated = 0
    total_cost = 0.0
    total_tokens = 0

    for g in labeled:
        fname = g["email_file"]
        if fname not in preds:
            continue
        evaluated += 1
        rec = preds[fname]
        pred = rec["data"]
        total_cost += rec.get("cost_usd", 0.0)
        total_tokens += rec.get("input_tokens", 0) + rec.get("output_tokens", 0)

        g_cust = _norm(g.get("customer"))
        p_cust = _norm(pred.get("customer"))
        if g_cust and (g_cust in p_cust or p_cust in g_cust):
            correct["customer"] += 1

        if _norm(g.get("order_id")) == _norm(pred.get("order_id")):
            correct["order_id"] += 1

        if _norm(g.get("intent")) == _norm(pred.get("intent")):
            correct["intent"] += 1

        if set(g.get("secondary_intents", [])) == set(pred.get("secondary_intents", [])):
            correct["secondary_intents"] += 1

        if g.get("line_item_count") == len(pred.get("line_items", [])):
            correct["line_item_count"] += 1

    if evaluated == 0:
        print("No overlap between gold_labels.json and results.jsonl yet.")
        return {}

    print(f"\n=== Field-Level Accuracy Report ({evaluated} labeled emails | 0 tokens used) ===")
    metrics = {}
    for f in fields:
        acc = (correct[f] / evaluated) * 100
        metrics[f] = round(acc, 1)
        print(f"  {f:<20}: {correct[f]:>2}/{evaluated:<2} ({acc:5.1f}%)")

    overall = sum(metrics.values()) / len(metrics)
    avg_cost = total_cost / evaluated
    avg_tok = total_tokens / evaluated
    print("  ----------------------------------------")
    print(f"  {'OVERALL AVG':<20}: {overall:5.1f}%")
    print(f"  {'Avg tokens / email':<20}: {avg_tok:.0f}")
    print(f"  {'Avg cost / email':<20}: ${avg_cost:.6f}\n")

    return {
        "evaluated": evaluated,
        "overall_accuracy_pct": round(overall, 1),
        "avg_tokens_per_email": round(avg_tok, 1),
        "avg_cost_per_email_usd": round(avg_cost, 6),
        "fields": metrics,
    }
