import json
from pathlib import Path

BUDGET_FILE = Path("challenge_04/outputs/token_budget.json")
GLOBAL_TOKEN_LIMIT = 9_000  # Kept inside your 8k-10k target band (embeddings are local = 0 tokens)


class BudgetExceededError(RuntimeError):
    """Raised when the Challenge 4 LLM token budget is reached."""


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


def check_budget(min_needed: int = 20) -> None:
    state = _load_state()
    remaining = state["limit"] - state["used"]
    if remaining < min_needed:
        raise BudgetExceededError(
            f"Challenge 4 token cap reached: {state['used']:,}/{state['limit']:,} tokens used "
            f"(remaining: {max(0, remaining):,})."
        )


def record_usage(command: str, tokens: int) -> dict:
    state = _load_state()
    added = max(0, int(tokens))
    state["used"] += added
    state["by_command"][command] = state["by_command"].get(command, 0) + added
    _save_state(state)
    return state


def reset_budget(limit: int = GLOBAL_TOKEN_LIMIT) -> None:
    _save_state({"limit": limit, "used": 0, "by_command": {}})


def print_status() -> None:
    state = _load_state()
    rem = max(0, state["limit"] - state["used"])
    print(f"\n=== Challenge 4 LLM Token Budget ({BUDGET_FILE}) ===")
    print(f"  Used      : {state['used']:,} / {state['limit']:,} tokens")
    print(f"  Remaining : {rem:,} tokens")
    print("  Note      : Local sentence-transformers embeddings use 0 API tokens.")
    if state["by_command"]:
        print("  Breakdown :")
        for cmd, tok in state["by_command"].items():
            print(f"    - {cmd:<14}: {tok:,} tokens")
    print()
