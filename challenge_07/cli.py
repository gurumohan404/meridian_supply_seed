import argparse
from pathlib import Path
import sys

from challenge_07.agent import run_agent_loop
from challenge_07.budget import BudgetExceededError, get_remaining, print_status, reset_budget
from challenge_07.store import init_and_seed


def cmd_seed(args: argparse.Namespace) -> None:
    info = init_and_seed(catalog_csv=args.catalog_csv)
    print(f"Seeded C7 DB at {info['db_path']} (catalog={info['catalog_seeded']}, orders={info['orders_seeded']}).")


def cmd_run(args: argparse.Namespace) -> None:
    out = run_agent_loop(
        prompt=args.prompt,
        model=args.model,
        max_steps=args.max_steps,
        max_tokens=args.max_tokens,
        timeout_sec=args.timeout,
        use_todo=args.todo,
        debug=args.debug,
        command_tag=args.tag,
    )
    print(f"\n{out['answer']}\n")
    print(
        f"[summary: steps={out['steps_used']}, tool_calls={out['tool_calls_count']}, "
        f"run_tokens={out['tokens_used']}, stop={out['stop_reason']}, remaining_budget={out['remaining_budget']:,}]"
    )


def main() -> None:
    parser = argparse.ArgumentParser(
        prog="python -m challenge_07.cli",
        description="Challenge 7: Agent loop from scratch (10k Token Cap)",
    )
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_seed = sub.add_parser("seed", help="Seed Challenge 7 SQLite database")
    p_seed.add_argument("--catalog-csv", type=Path, default=Path("data/catalog.csv"))

    p_run = sub.add_parser("run", help="Run autonomous tool loop")
    p_run.add_argument("prompt", type=str)
    p_run.add_argument("--model", type=str, default=None)
    p_run.add_argument("--max-steps", type=int, default=8)
    p_run.add_argument("--max-tokens", type=int, default=180)
    p_run.add_argument("--timeout", type=float, default=45.0)
    p_run.add_argument("--todo", action="store_true", help="Stretch: enable manage_todo planning tool")
    p_run.add_argument("--tag", type=str, default="run")
    p_run.add_argument("--debug", action="store_true")

    p_bud = sub.add_parser("budget", help="Show or reset 10,000-token budget")
    p_bud.add_argument("--reset", action="store_true")
    p_bud.add_argument("--limit", type=int, default=10000)

    args = parser.parse_args()
    try:
        if args.cmd == "seed":
            cmd_seed(args)
        elif args.cmd == "run":
            cmd_run(args)
        elif args.cmd == "budget":
            if args.reset:
                reset_budget(limit=args.limit)
                print(f"Budget reset to 0 / {args.limit:,}.")
            print_status()
    except BudgetExceededError as exc:
        print(f"\n[BUDGET STOP] {exc}", file=sys.stderr)
        print_status()
        sys.exit(2)


if __name__ == "__main__":
    main()
