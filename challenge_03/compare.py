from pathlib import Path

from challenge_03.evaluate import evaluate_results
from challenge_03.extractor import batch_extract


def compare_models(
    emails_dir: Path,
    gold_path: Path,
    small_model: str,
    large_model: str,
    output_dir: Path,
    only_labeled: bool = True,
    limit: int | None = None,
    delay_s: float = 1.0,
) -> None:
    """Stretch: compare small cheap model vs large model on the same curated emails."""
    rows = []
    for label, model in [("Small/Cheap", small_model), ("Large", large_model)]:
        safe = model.replace("/", "_").replace(":", "_")
        res_path = output_dir / f"results_{safe}.jsonl"
        rev_path = output_dir / f"needs_review_{safe}.jsonl"

        print(f"\n>>> Running {label} model: {model}")
        batch_extract(
            emails_dir=emails_dir,
            results_path=res_path,
            review_path=rev_path,
            model=model,
            gold_path=gold_path,
            only_labeled=only_labeled,
            limit=limit,
            max_tokens=250,
            delay_s=delay_s,
            resume=True,
            command_tag="compare",
        )
        metrics = evaluate_results(res_path, gold_path)
        rows.append((label, model, metrics))

    print("\n================ MODEL COMPARISON ================")
    print(f"{'Tier':<12} | {'Model':<30} | {'Acc %':>6} | {'Tok/Email':>9} | {'Cost/Email':>10}")
    print("-" * 80)
    for label, model, m in rows:
        acc = m.get("overall_accuracy_pct", 0.0)
        tok = m.get("avg_tokens_per_email", 0.0)
        cost = m.get("avg_cost_per_email_usd", 0.0)
        print(f"{label:<12} | {model:<30} | {acc:5.1f}% | {tok:9.0f} | ${cost:9.6f}")
    print("==================================================\n")
