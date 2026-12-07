import argparse
import json
from pathlib import Path
import sys

from challenge_09.agent import run_c9_agent
from challenge_09.budget import BudgetExceededError, STEP_METER_FILE, get_remaining, print_status, reset_budget
from challenge_09.context_mgr import customer_memory_op, read_scratchpad
from challenge_09.store import init_and_seed
from challenge_09.tools_catalog import total_catalog_count


def cmd_seed(args: argparse.Namespace) -> None:
    info = init_and_seed(catalog_csv=args.catalog_csv)
    print(f"Seeded C9 DB at {info['db_path']} (catalog={info['catalog_seeded']}, orders={info['orders_seeded']}).")


def cmd_run(args: argparse.Namespace) -> None:
    out = run_c9_agent(
        prompt=args.prompt,
        model=args.model,
        max_steps=args.max_steps,
        max_tokens=args.max_tokens,
        compact_after_chars=args.compact_after,
        tools_on_demand=not args.all_tools,
        prompt_caching=not args.no_cache,
        kill_at_step=args.kill_at_step,
        debug=args.debug,
        command_tag=args.tag,
    )
    print(f"\n{out['answer']}\n")
    print(
        f"[steps={out['steps_used']}, tokens={out['tokens_used']}, "
        f"stop={out['stop_reason']}, remaining_budget={out['remaining_budget']:,}]"
    )


def cmd_memory(args: argparse.Namespace) -> None:
    res = customer_memory_op(
        action=args.action,
        customer_name=args.customer,
        key=args.key,
        value=args.value,
    )
    print(json.dumps(res, indent=2))


def cmd_notes(args: argparse.Namespace) -> None:
    print(read_scratchpad())


def cmd_report(args: argparse.Namespace) -> None:
    print(f"Total tool catalog entries available: {total_catalog_count()}")
    if STEP_METER_FILE.exists():
        rows = [json.loads(line) for line in STEP_METER_FILE.read_text(encoding="utf-8").splitlines() if line.strip()]
        print(f"Recorded metered steps: {len(rows)}")
        for r in rows[-10:]:
            print(" ", json.dumps(r))
    else:
        print("No metered steps recorded yet.")


def main() -> None:
    parser = argparse.ArgumentParser(
        prog="python -m challenge_09.cli",
        description="Challenge 9: Context engineering and memory (10k Token Cap)",
    )
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_seed = sub.add_parser("seed", help="Seed Challenge 9 SQLite DB")
    p_seed.add_argument("--catalog-csv", type=Path, default=Path("data/catalog.csv"))

    p_run = sub.add_parser("run", help="Run context-engineered agent loop")
    p_run.add_argument("prompt", type=str)
    p_run.add_argument("--model", type=str, default=None)
    p_run.add_argument("--max-steps", type=int, default=8)
    p_run.add_argument("--max-tokens", type=int, default=150)
    p_run.add_argument("--compact-after", type=int, default=1200)
    p_run.add_argument("--all-tools", action="store_true", help="Load all 50+ tools upfront instead of on demand")
    p_run.add_argument("--no-cache", action="store_true", help="Disable prompt caching optimization")
    p_run.add_argument("--kill-at-step", type=int, default=None, help="Simulate stopping/killing at step N")
    p_run.add_argument("--tag", type=str, default="run")
    p_run.add_argument("--debug", action="store_true")

    p_mem = sub.add_parser("memory", help="Read/write/update per-customer long-term memory")
    p_mem.add_argument("action", choices=["read", "write", "update"])
    p_mem.add_argument("--customer", required=True)
    p_mem.add_argument("--key", default="preferences")
    p_mem.add_argument("--value", default="")

    sub.add_parser("notes", help="Print current notes.md scratchpad")
    sub.add_parser("report", help="Print step budget meter & catalog stats")

    p_bud = sub.add_parser("budget", help="Show or reset 10,000-token budget")
    p_bud.add_argument("--reset", action="store_true")
    p_bud.add_argument("--limit", type=int, default=10000)

    args = parser.parse_args()
    try:
        if args.cmd == "seed":
            cmd_seed(args)
        elif args.cmd == "run":
            cmd_run(args)
        elif args.cmd == "memory":
            cmd_memory(args)
        elif args.cmd == "notes":
            cmd_notes(args)
        elif args.cmd == "report":
            cmd_report(args)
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
