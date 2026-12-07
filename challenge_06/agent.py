import json
import os
import sys
import time
from dotenv import load_dotenv
from openai import APIConnectionError, APITimeoutError, OpenAI, RateLimitError

from challenge_06.budget import check_budget, get_remaining, record_usage
from challenge_06.tools import build_tool_schemas, execute_tool

load_dotenv()

SYSTEM_PROMPT = (
    "You are Desk for Meridian Supply Co. with tool access.\n"
    "Rules:\n"
    "- Use tools for live order lookup, stock checks, catalog search, arithmetic/discounts, and policy citations.\n"
    "- If an order or SKU is not found, report it clearly and politely without inventing facts.\n"
    "- You do NOT have permission to cancel or mutate orders; if asked to cancel an order, state that order cancellation requires an authorized operations workflow.\n"
    "- When quoting policies, include exact citations like [01_returns_and_rma.md#1]."
)


def _get_client_and_model(model_override: str | None = None) -> tuple[OpenAI, str]:
    api_key = os.getenv("LLM_API_KEY") or os.getenv("OPENAI_API_KEY")
    if not api_key:
        raise ValueError("Missing LLM_API_KEY in .env")
    base_url = os.getenv("LLM_BASE_URL") or os.getenv("OPENAI_BASE_URL") or None
    model = model_override or os.getenv("LLM_MODEL") or "gpt-4o-mini"
    return OpenAI(api_key=api_key, base_url=base_url, timeout=45.0, max_retries=0), model


def run_agent(
    prompt: str,
    model: str | None = None,
    max_rounds: int = 5,
    max_tokens: int = 180,
    bad_descriptions: bool = False,
    debug: bool = False,
    command_tag: str = "ask",
) -> str:
    """
    Multi-round tool-calling loop capped by max_rounds and the shared 10,000-token budget.
    Supports parallel tool calls (2+ tools in one turn) and sequential multi-step tool chains.
    """
    client, active_model = _get_client_and_model(model)
    tools = build_tool_schemas(bad_descriptions=bad_descriptions)

    messages: list[dict] = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": prompt},
    ]

    for round_num in range(1, max_rounds + 1):
        check_budget(min_needed=50)

        resp = None
        for attempt in range(1, 4):
            try:
                resp = client.chat.completions.create(
                    model=active_model,
                    messages=messages,
                    tools=tools,
                    tool_choice="auto",
                    temperature=0.0,
                    max_tokens=max_tokens,
                )
                break
            except (RateLimitError, APITimeoutError, APIConnectionError) as exc:
                if attempt < 3:
                    wait = 2 ** attempt
                    if debug:
                        print(f"  [retry {attempt}/3] {type(exc).__name__}, waiting {wait}s...", file=sys.stderr)
                    time.sleep(wait)
                else:
                    raise

        if resp is None:
            raise RuntimeError("Empty API response.")

        in_tok = resp.usage.prompt_tokens if resp.usage else max(20, sum(len(json.dumps(m)) for m in messages) // 4)
        out_tok = resp.usage.completion_tokens if resp.usage else 40
        record_usage(command_tag, in_tok + out_tok)

        msg = resp.choices[0].message
        tool_calls = getattr(msg, "tool_calls", None) or []

        if not tool_calls:
            final_text = (msg.content or "").strip()
            if debug:
                print(f"  [done in {round_num} round(s) | remaining budget: {get_remaining():,}]")
            return final_text

        # Append assistant message with requested tool_calls
        assistant_msg: dict = {
            "role": "assistant",
            "content": msg.content or "",
            "tool_calls": [
                {
                    "id": tc.id,
                    "type": "function",
                    "function": {
                        "name": tc.function.name,
                        "arguments": tc.function.arguments,
                    },
                }
                for tc in tool_calls
            ],
        }
        messages.append(assistant_msg)

        if debug:
            print(f"  [round {round_num}] model requested {len(tool_calls)} tool call(s)")

        for tc in tool_calls:
            tool_out = execute_tool(tc.function.name, tc.function.arguments, debug=debug)
            messages.append(
                {
                    "role": "tool",
                    "tool_call_id": tc.id,
                    "content": tool_out,
                }
            )

    # Final synthesis pass if max_rounds was reached while still requesting tools
    check_budget(min_needed=50)
    final_resp = client.chat.completions.create(
        model=active_model,
        messages=messages + [{"role": "user", "content": "Provide the final answer now from the tool outputs above."}],
        temperature=0.0,
        max_tokens=max_tokens,
    )
    in_tok = final_resp.usage.prompt_tokens if final_resp.usage else 60
    out_tok = final_resp.usage.completion_tokens if final_resp.usage else 50
    record_usage(command_tag, in_tok + out_tok)
    return (final_resp.choices[0].message.content or "").strip()
