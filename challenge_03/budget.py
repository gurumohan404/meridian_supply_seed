import json
from pathlib import Path

BUDGET_FILE = Path("challenge_03/outputs/token_budget.json")
GLOBAL_TOKEN_LIMIT = 10_000


class BudgetExceededError(RuntimeError):
    """Raised when the global 10,000-token Challenge 3 budget is exhausted."""


def _load_state() -> dict:
    if BUDGET_FILE.exists():
        return json.loads(BUDGET_FILE.read_text(encoding="utf-8"))
    return {
        "limit": GLOBAL_TOKEN_LIMIT,
        "used": 0,
        "by_command": {},
    }


def _save_state(state: dict) -> None:
    BUDGET_FILE.parent.mkdir(parents=True, exist_ok=True)
    BUDGET_FILE.write_text(json.dumps(state, indent=2), encoding="utf-8")


def get_remaining() -> int:
    state = _load_state()
    return max(0, state["limit"] - state["used"])


def check_budget(min_needed: int = 1) -> None:
    state = _load_state()
    remaining = state["limit"] - state["used"]
    if remaining < min_needed:
        raise BudgetExceededError(
            f"Global Challenge 3 token cap reached: {state['used']}/{state['limit']} tokens used "
            f"(remaining: {max(0, remaining)})."
        )


def record_usage(command: str, in_tok: int, out_tok: int) -> dict:
    state = _load_state()
    added = int(in_tok) + int(out_tok)
    state["used"] += added
    state["by_command"][command] = state["by_command"].get(command, 0) + added
    _save_state(state)
    return state


def reset_budget(limit: int = GLOBAL_TOKEN_LIMIT) -> None:
    _save_state({"limit": limit, "used": 0, "by_command": {}})


def print_status() -> None:
    state = _load_state()
    rem = max(0, state["limit"] - state["used"])
    print(f"\n=== Global Token Budget ({BUDGET_FILE}) ===")
    print(f"  Used      : {state['used']:,} / {state['limit']:,} tokens")
    print(f"  Remaining : {rem:,} tokens")
    if state["by_command"]:
        print("  Breakdown :")
        for cmd, tok in state["by_command"].items():
            print(f"    - {cmd:<12}: {tok:,} tokens")
    print()
