import argparse
from pathlib import Path
import sys

from challenge_06.agent import run_agent
from challenge_06.budget import BudgetExceededError, get_remaining, print_status, reset_budget
from challenge_06.store import init_and_seed


def cmd_seed(args: argparse.Namespace) -> None:
    info = init_and_seed(catalog_csv=args.catalog_csv)
    print(f"Seeded SQLite DB at {info['db_path']} (catalog_rows={info['catalog_seeded']}, orders={info['orders_seeded']}).")


def cmd_ask(args: argparse.Namespace) -> None:
    ans = run_agent(
        prompt=args.question,
        model=args.model,
        max_rounds=args.max_rounds,
        max_tokens=args.max_tokens,
        bad_descriptions=args.bad_descriptions,
        debug=args.debug,
        command_tag="ask",
    )
    print(ans)


def main() -> None:
    parser = argparse.ArgumentParser(
        prog="python -m challenge_06.cli",
        description="Challenge 6: Tool calling (10k Token Cap)",
    )
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_seed = sub.add_parser("seed", help="Initialize and seed local SQLite orders & stock DB")
    p_seed.add_argument("--catalog-csv", type=Path, default=Path("data/catalog.csv"))

    p_ask = sub.add_parser("ask", help="Run tool-calling agent on a prompt")
    p_ask.add_argument("question", type=str)
    p_ask.add_argument("--model", type=str, default=None)
    p_ask.add_argument("--max-rounds", type=int, default=5)
    p_ask.add_argument("--max-tokens", type=int, default=180)
    p_ask.add_argument("--bad-descriptions", action="store_true", help="Stretch: degrade tool descriptions")
    p_ask.add_argument("--debug", action="store_true")

    p_bud = sub.add_parser("budget", help="Show or reset 10,000-token budget")
    p_bud.add_argument("--reset", action="store_true")
    p_bud.add_argument("--limit", type=int, default=10000)

    args = parser.parse_args()
    try:
        if args.cmd == "seed":
            cmd_seed(args)
        elif args.cmd == "ask":
            cmd_ask(args)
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
