import json
from pathlib import Path

BUDGET_FILE = Path("challenge_09/outputs/token_budget.json")
STEP_METER_FILE = Path("challenge_09/outputs/step_meter.jsonl")
GLOBAL_TOKEN_LIMIT = 10_000


class BudgetExceededError(RuntimeError):
    """Raised when the Challenge 9 10,000-token budget is reached."""


def _load_state() -> dict:
    if BUDGET_FILE.exists():
        return json.loads(BUDGET_FILE.read_text(encoding="utf-8"))
    return {
        "limit": GLOBAL_TOKEN_LIMIT,
        "used": 0,
        "cached_tokens": 0,
        "by_command": {},
    }


def _save_state(state: dict) -> None:
    BUDGET_FILE.parent.mkdir(parents=True, exist_ok=True)
    BUDGET_FILE.write_text(json.dumps(state, indent=2), encoding="utf-8")


def get_remaining() -> int:
    state = _load_state()
    return max(0, state["limit"] - state["used"])


def check_budget(min_needed: int = 25) -> None:
    state = _load_state()
    remaining = state["limit"] - state["used"]
    if remaining < min_needed:
        raise BudgetExceededError(
            f"Challenge 9 token budget reached: {state['used']:,}/{state['limit']:,} tokens used "
            f"(remaining: {max(0, remaining):,})."
        )


def record_usage(command: str, tokens: int, cached_tokens: int = 0) -> dict:
    state = _load_state()
    added = max(0, int(tokens))
    cached = max(0, int(cached_tokens))
    state["used"] += added
    state["cached_tokens"] = state.get("cached_tokens", 0) + cached
    state["by_command"][command] = state["by_command"].get(command, 0) + added
    _save_state(state)
    return state


def record_step_breakdown(entry: dict) -> None:
    STEP_METER_FILE.parent.mkdir(parents=True, exist_ok=True)
    with STEP_METER_FILE.open("a", encoding="utf-8") as f:
        f.write(json.dumps(entry) + "\n")


def reset_budget(limit: int = GLOBAL_TOKEN_LIMIT) -> None:
    _save_state({"limit": limit, "used": 0, "cached_tokens": 0, "by_command": {}})
    if STEP_METER_FILE.exists():
        STEP_METER_FILE.unlink()


def print_status() -> None:
    state = _load_state()
    rem = max(0, state["limit"] - state["used"])
    print(f"\n=== Challenge 9 Token Budget ({BUDGET_FILE}) ===")
    print(f"  Used          : {state['used']:,} / {state['limit']:,} tokens")
    print(f"  Remaining     : {rem:,} tokens")
    print(f"  Cached tokens : {state.get('cached_tokens', 0):,}")
    if state["by_command"]:
        print("  Breakdown     :")
        for cmd, tok in state["by_command"].items():
            print(f"    - {cmd:<18}: {tok:,} tokens")
    print()
