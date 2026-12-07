import json
from pathlib import Path
import sys

from desk.config import DEFAULT_MAX_HISTORY_TOKENS, SESSIONS_DIR, SYSTEM_PROMPT
from desk.llm import approx_messages_tokens, stream_chat


class ChatSession:
    def __init__(self, max_history_tokens: int = DEFAULT_MAX_HISTORY_TOKENS) -> None:
        self.max_history_tokens = max_history_tokens
        self.messages: list[dict[str, str]] = [{"role": "system", "content": SYSTEM_PROMPT}]
        self.total_input_tokens = 0
        self.total_output_tokens = 0

    def reset(self) -> None:
        self.messages = [{"role": "system", "content": SYSTEM_PROMPT}]
        self.total_input_tokens = 0
        self.total_output_tokens = 0

    def add_message(self, role: str, content: str) -> None:
        self.messages.append({"role": role, "content": content})

    def trim_history(self) -> int:
        """
        Sliding window: drop oldest turns when history exceeds max_history_tokens.
        Stretch goal: keep index 0 (system prompt) and index 1 (first user message) pinned.
        Returns number of dropped messages.
        """
        dropped = 0
        # Keep at least: system (0), first user msg (1), and latest user msg (-1)
        while (
            approx_messages_tokens(self.messages) > self.max_history_tokens
            and len(self.messages) > 3
        ):
            # Drop the oldest unpinned message (index 2)
            self.messages.pop(2)
            dropped += 1
            # If we dropped a user message and the next one is its assistant reply, drop the pair
            if len(self.messages) > 3 and self.messages[2]["role"] == "assistant":
                self.messages.pop(2)
                dropped += 1
        return dropped

    def save(self, name: str) -> Path:
        SESSIONS_DIR.mkdir(parents=True, exist_ok=True)
        safe_name = "".join(c for c in name if c.isalnum() or c in ("-", "_"))
        if not safe_name:
            raise ValueError("Session name must contain letters, numbers, '-' or '_'.")
        path = SESSIONS_DIR / f"{safe_name}.json"
        payload = {
            "messages": self.messages,
            "total_input_tokens": self.total_input_tokens,
            "total_output_tokens": self.total_output_tokens,
        }
        path.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
        return path

    def load(self, name: str) -> Path:
        safe_name = "".join(c for c in name if c.isalnum() or c in ("-", "_"))
        path = SESSIONS_DIR / f"{safe_name}.json"
        if not path.exists():
            raise FileNotFoundError(f"Session '{safe_name}' not found at {path}")
        payload = json.loads(path.read_text(encoding="utf-8"))
        self.messages = payload["messages"]
        self.total_input_tokens = payload.get("total_input_tokens", 0)
        self.total_output_tokens = payload.get("total_output_tokens", 0)
        return path


def run_chat(
    model: str,
    temperature: float | None = None,
    max_history_tokens: int = DEFAULT_MAX_HISTORY_TOKENS,
    load_session: str | None = None,
) -> None:
    session = ChatSession(max_history_tokens=max_history_tokens)

    if load_session:
        try:
            path = session.load(load_session)
            print(f"[Loaded session from {path} ({len(session.messages) - 1} messages)]")
        except Exception as exc:
            print(f"Error loading session: {exc}", file=sys.stderr)
            sys.exit(1)

    print(
        f"Meridian Desk Chat (model: {model} | window: {max_history_tokens} tok)\n"
        "Commands: /reset, /save <name>, /load <name>, /exit\n"
    )

    while True:
        try:
            user_input = input("You> ").strip()
        except (EOFError, KeyboardInterrupt):
            print("\nExiting chat.")
            break

        if not user_input:
            continue

        # Handle slash commands
        if user_input.startswith("/"):
            parts = user_input.split(maxsplit=1)
            cmd = parts[0].lower()
            arg = parts[1].strip() if len(parts) > 1 else ""

            if cmd in ("/exit", "/quit"):
                print("Goodbye.")
                break
            elif cmd == "/reset":
                session.reset()
                print("[Conversation reset.]\n")
                continue
            elif cmd == "/save":
                if not arg:
                    print("Usage: /save <name>\n")
                    continue
                try:
                    path = session.save(arg)
                    print(f"[Saved session to {path}]\n")
                except Exception as exc:
                    print(f"Error: {exc}\n", file=sys.stderr)
                continue
            elif cmd == "/load":
                if not arg:
                    print("Usage: /load <name>\n")
                    continue
                try:
                    path = session.load(arg)
                    print(f"[Loaded session from {path} ({len(session.messages) - 1} messages)]\n")
                except Exception as exc:
                    print(f"Error: {exc}\n", file=sys.stderr)
                continue
            else:
                print(f"Unknown command '{cmd}'. Available: /reset, /save <name>, /load <name>, /exit\n")
                continue

        # Normal user turn
        session.add_message("user", user_input)
        dropped = session.trim_history()
        if dropped:
            print(f"[Window trimmed {dropped} oldest message(s); system prompt & first message pinned]")

        print("Desk> ", end="", flush=True)

        def _print_chunk(chunk: str) -> None:
            print(chunk, end="", flush=True)

        try:
            result = stream_chat(
                messages=session.messages,
                model=model,
                on_token=_print_chunk,
                temperature=temperature,
            )
            print()  # Newline after stream finishes
        except Exception as exc:
            # Roll back the failed user message so the user can retry cleanly
            session.messages.pop()
            print(f"\nError: {exc}\n", file=sys.stderr)
            continue

        session.add_message("assistant", result.text)
        session.total_input_tokens += result.input_tokens
        session.total_output_tokens += result.output_tokens

        cost_str = (
            f"${result.estimated_cost_usd:.6f}"
            if result.estimated_cost_usd is not None
            else "N/A"
        )
        running_total = session.total_input_tokens + session.total_output_tokens
        print(
            f"--- turn: {result.input_tokens} in / {result.output_tokens} out "
            f"| total: {session.total_input_tokens} in / {session.total_output_tokens} out "
            f"({running_total} tok) | {result.latency_s:.2f}s | est. cost: {cost_str} ---\n"
        )