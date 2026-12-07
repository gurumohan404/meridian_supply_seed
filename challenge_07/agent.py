import json
import os
import sys
import time
from dotenv import load_dotenv
from openai import APIConnectionError, APITimeoutError, OpenAI, RateLimitError

from challenge_07.budget import (
    BudgetExceededError,
    TimeoutExceededError,
    WallClockGuard,
    check_budget,
    get_remaining,
    record_usage,
)
from challenge_07.tools import append_trace, get_schemas, run_tool

load_dotenv()

SYSTEM_PROMPT = (
    "You are Desk for Meridian Supply Co. running an autonomous tool loop.\n"
    "Rules:\n"
    "- Inspect order/stock/shipment records and search policy docs using tools before answering.\n"
    "- Never repeat the exact same tool call with identical arguments.\n"
    "- When drafting an apology or customer outreach, call draft_email() so a draft is saved in outbox/.\n"
    "- Do not invent order IDs, stock counts, or policy citations; if a task is impossible or hits limits, summarize partial findings clearly."
)


def _client_and_model(model_override: str | None = None) -> tuple[OpenAI, str]:
    key = os.getenv("LLM_API_KEY") or os.getenv("OPENAI_API_KEY")
    if not key:
        raise ValueError("Missing LLM_API_KEY in .env")
    base = os.getenv("LLM_BASE_URL") or os.getenv("OPENAI_BASE_URL") or None
    model = model_override or os.getenv("LLM_MODEL") or "gpt-4o-mini"
    return OpenAI(api_key=key, base_url=base, timeout=45.0, max_retries=0), model


def _canonical_call_key(name: str, raw_args: str | dict | None) -> str:
    if isinstance(raw_args, dict):
        norm = json.dumps(raw_args, sort_keys=True)
    else:
        try:
            norm = json.dumps(json.loads(raw_args or "{}"), sort_keys=True)
        except Exception:
            norm = str(raw_args or "").strip()
    return f"{name}:{norm}"


def run_agent_loop(
    prompt: str,
    model: str | None = None,
    max_steps: int = 8,
    max_tokens: int = 180,
    timeout_sec: float = 45.0,
    use_todo: bool = False,
    debug: bool = False,
    command_tag: str = "run",
) -> dict:
    """
    From-scratch agent loop with stop conditions:
      1. max_steps
      2. 10k token budget (check_budget)
      3. wall-clock timeout (WallClockGuard)
      4. repeated identical tool call detector
    Returns a summary dict including steps_used, tool_calls_count, tokens_used, and final_answer.
    """
    client, active_model = _client_and_model(model)
    tools = get_schemas(use_todo=use_todo)
    guard = WallClockGuard(timeout_sec=timeout_sec)

    messages: list[dict] = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": prompt},
    ]

    seen_calls: set[str] = set()
    total_tokens_this_run = 0
    tool_calls_count = 0
    steps_used = 0
    final_answer = ""
    stop_reason = "completed"

    for step in range(1, max_steps + 1):
        steps_used = step
        try:
            guard.check()
            check_budget(min_needed=40)
        except (BudgetExceededError, TimeoutExceededError) as stop_exc:
            stop_reason = type(stop_exc).__name__
            if debug:
                print(f"  [stop @ step {step}] {stop_exc}")
            break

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
            stop_reason = "empty_response"
            break

        in_tok = resp.usage.prompt_tokens if resp.usage else max(25, sum(len(json.dumps(m)) for m in messages) // 4)
        out_tok = resp.usage.completion_tokens if resp.usage else 45
        step_tok = in_tok + out_tok
        total_tokens_this_run += step_tok
        record_usage(command_tag, step_tok)

        msg = resp.choices[0].message
        tool_calls = getattr(msg, "tool_calls", None) or []

        if not tool_calls:
            final_answer = (msg.content or "").strip()
            trace_entry = {
                "step": step,
                "tool": "FINAL_RESPONSE",
                "args": {},
                "result_bytes": len(final_answer.encode("utf-8")),
                "tokens_used": step_tok,
                "elapsed_sec": guard.elapsed(),
            }
            append_trace(trace_entry)
            if debug:
                print(f"  [step {step}] tool=FINAL_RESPONSE | tokens={step_tok} | elapsed={guard.elapsed()}s")
            stop_reason = "finished"
            break

        assistant_msg: dict = {
            "role": "assistant",
            "content": msg.content or "",
            "tool_calls": [
                {
                    "id": tc.id,
                    "type": "function",
                    "function": {"name": tc.function.name, "arguments": tc.function.arguments},
                }
                for tc in tool_calls
            ],
        }
        messages.append(assistant_msg)

        for tc in tool_calls:
            tool_calls_count += 1
            call_key = _canonical_call_key(tc.function.name, tc.function.arguments)

            if call_key in seen_calls:
                dup_payload = json.dumps({
                    "ok": False,
                    "error": "DUPLICATE_CALL_STOP",
                    "message": f"Repeated identical call '{call_key}' blocked; synthesize answer or pick a new step.",
                })
                messages.append({"role": "tool", "tool_call_id": tc.id, "content": dup_payload})
                trace_entry = {
                    "step": step,
                    "tool": tc.function.name,
                    "args": tc.function.arguments,
                    "result_bytes": len(dup_payload.encode("utf-8")),
                    "tokens_used": step_tok,
                    "duplicate_blocked": True,
                }
                append_trace(trace_entry)
                if debug:
                    print(f"  [step {step}] tool={tc.function.name} [DUPLICATE BLOCKED] | tokens={step_tok}")
                stop_reason = "duplicate_call_detected"
                continue

            seen_calls.add(call_key)
            tool_out, res_bytes = run_tool(tc.function.name, tc.function.arguments)
            messages.append({"role": "tool", "tool_call_id": tc.id, "content": tool_out})
            trace_entry = {
                "step": step,
                "tool": tc.function.name,
                "args": tc.function.arguments,
                "result_bytes": res_bytes,
                "tokens_used": step_tok,
                "elapsed_sec": guard.elapsed(),
            }
            append_trace(trace_entry)
            if debug:
                print(
                    f"  [step {step}] tool={tc.function.name} | args={tc.function.arguments} "
                    f"| result_size={res_bytes}B | tokens={step_tok}"
                )

    if not final_answer:
        # Best-effort partial summary within remaining budget if loop stopped early
        if get_remaining() >= 40:
            try:
                synth = client.chat.completions.create(
                    model=active_model,
                    messages=messages + [
                        {
                            "role": "user",
                            "content": f"Stop reason: {stop_reason}. Summarize what was found/completed so far and what remains incomplete.",
                        }
                    ],
                    temperature=0.0,
                    max_tokens=min(max_tokens, 140),
                )
                s_in = synth.usage.prompt_tokens if synth.usage else 50
                s_out = synth.usage.completion_tokens if synth.usage else 40
                total_tokens_this_run += s_in + s_out
                record_usage(command_tag, s_in + s_out)
                final_answer = (synth.choices[0].message.content or "").strip()
            except Exception:
                final_answer = f"Stopped ({stop_reason}) after {steps_used} step(s) and {total_tokens_this_run} tokens."
        else:
            final_answer = f"Stopped ({stop_reason}) after {steps_used} step(s) and {total_tokens_this_run} tokens."

    return {
        "answer": final_answer,
        "steps_used": steps_used,
        "tool_calls_count": tool_calls_count,
        "tokens_used": total_tokens_this_run,
        "stop_reason": stop_reason,
        "remaining_budget": get_remaining(),
    }
