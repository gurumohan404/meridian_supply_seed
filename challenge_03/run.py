import argparse
from pathlib import Path

from challenge_03.break_it import (
    check_hallucinated_skus,
    test_repair_pipeline_offline,
    test_unsourced_policy,
)
from challenge_03.budget import print_status, reset_budget
from challenge_03.compare import compare_models
from challenge_03.evaluate import evaluate_results
from challenge_03.extractor import batch_extract


def main() -> None:
    parser = argparse.ArgumentParser(
        prog="python -m challenge_03.run",
        description="Challenge 3: Structured Outputs (Curated 4-Email Suite + 10k Global Cap)",
    )
    sub = parser.add_subparsers(dest="cmd", required=True)

    # 1. Extract
    p_ext = sub.add_parser("extract", help="Extract OrderRequest JSON from emails")
    p_ext.add_argument("--emails-dir", type=Path, default=Path("data/emails"))
    p_ext.add_argument("--gold", type=Path, default=Path("challenge_03/gold_labels.json"))
    p_ext.add_argument("--results", type=Path, default=Path("challenge_03/outputs/results.jsonl"))
    p_ext.add_argument("--review", type=Path, default=Path("challenge_03/outputs/needs_review.jsonl"))
    p_ext.add_argument("--model", type=str, default=None)
    p_ext.add_argument("--only-labeled", action="store_true", help="Process only the curated emails in gold_labels.json")
    p_ext.add_argument("--files", nargs="+", default=None, help="Explicit .eml filenames to process")
    p_ext.add_argument("--limit", type=int, default=None)
    p_ext.add_argument("--max-tokens", type=int, default=250)
    p_ext.add_argument("--delay", type=float, default=1.0)
    p_ext.add_argument("--no-resume", action="store_true")

    # 2. Eval (0 tokens)
    p_eval = sub.add_parser("eval", help="Print field-level accuracy report (0 tokens)")
    p_eval.add_argument("--results", type=Path, default=Path("challenge_03/outputs/results.jsonl"))
    p_eval.add_argument("--gold", type=Path, default=Path("challenge_03/gold_labels.json"))

    # 3. Stretch: Compare
    p_cmp = sub.add_parser("compare", help="Compare small vs large model (shared 10k cap)")
    p_cmp.add_argument("--emails-dir", type=Path, default=Path("data/emails"))
    p_cmp.add_argument("--gold", type=Path, default=Path("challenge_03/gold_labels.json"))
    p_cmp.add_argument("--small-model", type=str, required=True)
    p_cmp.add_argument("--large-model", type=str, required=True)
    p_cmp.add_argument("--output-dir", type=Path, default=Path("challenge_03/outputs/compare"))
    p_cmp.add_argument("--limit", type=int, default=None)
    p_cmp.add_argument("--delay", type=float, default=1.0)

    # 4. Break It
    p_brk = sub.add_parser("break-it", help="Run Break-It checks (shared 10k cap)")
    p_brk.add_argument("--results", type=Path, default=Path("challenge_03/outputs/results.jsonl"))
    p_brk.add_argument("--catalog", type=Path, default=Path("data/catalog.csv"))
    p_brk.add_argument("--model", type=str, default=None)

    # 5. Offline validation/repair check (0 tokens)
    sub.add_parser("test-repair", help="Verify schema rejection & repair path offline (0 tokens)")

    # 6. Budget tracker
    p_bud = sub.add_parser("budget", help="Show or reset the global 10,000-token budget")
    p_bud.add_argument("--reset", action="store_true", help="Reset counter back to 0 / 10,000")

    args = parser.parse_args()

    if args.cmd == "extract":
        batch_extract(
            emails_dir=args.emails_dir,
            results_path=args.results,
            review_path=args.review,
            model=args.model,
            gold_path=args.gold,
            only_labeled=args.only_labeled,
            files=args.files,
            limit=args.limit,
            max_tokens=args.max_tokens,
            delay_s=args.delay,
            resume=not args.no_resume,
        )
        print_status()
    elif args.cmd == "eval":
        evaluate_results(args.results, args.gold)
    elif args.cmd == "compare":
        compare_models(
            emails_dir=args.emails_dir,
            gold_path=args.gold,
            small_model=args.small_model,
            large_model=args.large_model,
            output_dir=args.output_dir,
            only_labeled=True,
            limit=args.limit,
            delay_s=args.delay,
        )
        print_status()
    elif args.cmd == "break-it":
        check_hallucinated_skus(args.results, args.catalog)
        test_unsourced_policy(args.model)
        print_status()
    elif args.cmd == "test-repair":
        test_repair_pipeline_offline()
    elif args.cmd == "budget":
        if args.reset:
            reset_budget()
            print("Global token budget reset to 0 / 10,000.")
        print_status()


if __name__ == "__main__":
    main()
