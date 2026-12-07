import argparse
import json
from pathlib import Path
import sys

from challenge_10.agent import run_harness_agent
from challenge_10.budget import BudgetExceededError, get_remaining, print_status, reset_budget
from challenge_10.harness import (
    SESSIONS_DIR,
    discover_skills_index,
    evaluate_permission,
    load_project_instructions,
    run_sandbox_python,
)
from challenge_10.store import init_and_seed


def cmd_seed(args: argparse.Namespace) -> None:
    info = init_and_seed(catalog_csv=args.catalog_csv)
    print(f"Seeded C10 DB at {info['db_path']} (orders={info['orders_seeded']}).")


def cmd_skills(args: argparse.Namespace) -> None:
    idx = discover_skills_index()
    print(f"Discovered {len(idx)} skill(s):")
    for s in idx:
        print(f"  - {s['name']}: {s['one_line']}")


def cmd_run(args: argparse.Namespace) -> None:
    out = run_harness_agent(
        prompt=args.prompt,
        session_id=args.session,
        resume=args.resume,
        permission_mode=args.mode,
        interactive_ask=args.interactive,
        kill_at_step=args.kill_at_step,
        model=args.model,
        max_steps=args.max_steps,
        max_tokens=args.max_tokens,
        debug=args.debug,
        command_tag=args.tag,
    )
    print(f"\n{out['answer']}\n")
    print(
        f"[session={out['session_id']}, steps={out['steps_ran']}, tokens={out['tokens_used']}, "
        f"stop={out['stop_reason']}, verified={out['self_verified']}, rem={out['remaining_budget']:,}]"
    )


def cmd_perm_test(args: argparse.Namespace) -> None:
    dec, reason = evaluate_permission(
        tool_name=args.tool,
        arguments={"order_id": args.order_id, "amount_inr": args.amount},
        mode=args.mode,
        interactive_ask=False,
    )
    print(json.dumps({"tool": args.tool, "amount_inr": args.amount, "mode": args.mode, "decision": dec, "reason": reason}, indent=2))


def cmd_sandbox_test(args: argparse.Namespace) -> None:
    res = run_sandbox_python(args.code)
    print(json.dumps(res, indent=2))


def cmd_agents_md(args: argparse.Namespace) -> None:
    print(load_project_instructions())


def main() -> None:
    parser = argparse.ArgumentParser(
        prog="python -m challenge_10.cli",
        description="Challenge 10: Build the harness (10k Token Cap)",
    )
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_seed = sub.add_parser("seed", help="Seed Challenge 10 SQLite DB")
    p_seed.add_argument("--catalog-csv", type=Path, default=Path("data/catalog.csv"))

    sub.add_parser("skills", help="List discovered skills (one-line descriptions)")
    sub.add_parser("agents-md", help="Print AGENTS.md instructions")

    p_run = sub.add_parser("run", help="Run harness agent with permissions, hooks, skills & session log")
    p_run.add_argument("prompt", type=str)
    p_run.add_argument("--session", default="sess_c10")
    p_run.add_argument("--resume", action="store_true")
    p_run.add_argument("--mode", choices=["read-only", "ask-on-write", "auto"], default="ask-on-write")
    p_run.add_argument("--interactive", action="store_true")
    p_run.add_argument("--kill-at-step", type=int, default=None)
    p_run.add_argument("--model", type=str, default=None)
    p_run.add_argument("--max-steps", type=int, default=5)
    p_run.add_argument("--max-tokens", type=int, default=140)
    p_run.add_argument("--tag", default="run")
    p_run.add_argument("--debug", action="store_true")

    p_perm = sub.add_parser("perm-test", help="Test permission policy rules (e.g. refund > 5000 / > 10000)")
    p_perm.add_argument("--tool", default="issue_refund")
    p_perm.add_argument("--order-id", default="MS-10422")
    p_perm.add_argument("--amount", type=float, default=12000.0)
    p_perm.add_argument("--mode", choices=["read-only", "ask-on-write", "auto"], default="ask-on-write")

    p_sbx = sub.add_parser("sandbox-test", help="Test sandboxed Python isolation (home/network blocked)")
    p_sbx.add_argument("code", type=str)

    p_bud = sub.add_parser("budget", help="Show or reset 10,000-token budget")
    p_bud.add_argument("--reset", action="store_true")
    p_bud.add_argument("--limit", type=int, default=10000)

    args = parser.parse_args()
    try:
        if args.cmd == "seed":
            cmd_seed(args)
        elif args.cmd == "skills":
            cmd_skills(args)
        elif args.cmd == "agents-md":
            cmd_agents_md(args)
        elif args.cmd == "run":
            cmd_run(args)
        elif args.cmd == "perm-test":
            cmd_perm_test(args)
        elif args.cmd == "sandbox-test":
            cmd_sandbox_test(args)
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
