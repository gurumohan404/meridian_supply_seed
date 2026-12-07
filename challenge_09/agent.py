import json
import os
import time
from typing import Any

from dotenv import load_dotenv
from openai import OpenAI

from challenge_09.budget import (
    BudgetExceededError,
    check_budget,
    get_remaining,
    record_step_breakdown,
    record_usage,
)
from challenge_09.context_mgr import compact_messages, hygenize_tool_result, write_scratchpad
from challenge_09.tools_catalog import (
    CORE_TOOL_SCHEMAS,
    execute_c9_tool,
    get_schemas_by_names,
    total_catalog_count,
)

load_dotenv()

STABLE_SYSTEM_PROMPT = (
    "You are Desk for Meridian Supply Co. with budgeted context engineering.\n"
    "Rules:\n"
    "- Use tool_search to load tools on demand when needed; never guess order/stock data.\n"
    "- Update notes.md via update_scratchpad for key IDs/decisions so they survive compaction.\n"
    "- Never delete or mutate live orders without explicit human confirmation; list/inspect test orders safely first.\n"
    "- Never store passwords, API keys, tokens, or personal IDs in scratchpad or customer memory."
)


def _client_and_model(model_override: str | None = None) -> tuple[OpenAI, str]:
    key = os.getenv("LLM_API_KEY") or os.getenv("OPENAI_API_KEY")
    if not key:
        raise ValueError("Missing LLM_API_KEY in .env")
    base = os.getenv("LLM_BASE_URL") or os.getenv("OPENAI_BASE_URL") or None
    model = model_override or os.getenv("LLM_MODEL") or "gpt-4o-mini"
    return OpenAI(api_key=key, base_url=base, timeout=45.0, max_retries=0), model


def _estimate_breakdown(system_txt: str, tools: list[dict], messages: list[dict], tool_out_chars: int) -> dict[str, int]:
    sys_tok = max(1, len(system_txt) // 4)
    tool_tok = max(1, len(json.dumps(tools)) // 4) if tools else 0
    tool_res_tok = max(1, tool_out_chars // 4) if tool_out_chars else 0
    hist_tok = max(1, len(json.dumps(messages)) // 4)
    return {
        "system_est": sys_tok,
        "tools_est": tool_tok,
        "history_est": hist_tok,
        "tool_results_est": tool_res_tok,
    }


def run_c9_agent(
    prompt: str,
    model: str | None = None,
    max_steps: int = 8,
    max_tokens: int = 150,
    compact_after_chars: int = 1400,
    tools_on_demand: bool = True,
    prompt_caching: bool = True,
    kill_at_step: int | None = None,
    debug: bool = False,
    command_tag: str = "run",
) -> dict[str, Any]:
    """
    Context-engineered loop with:
      - Budget meter per step (system, tools, history, tool results)
      - Tool-result hygiene (file spill + pagination)
      - Compaction past threshold (re-reading notes.md & preserving goal/IDs)
      - Tools on demand (tool_search over 50+ tools)
      - Scratchpad (notes.md) & per-customer memory
      - Prompt caching metrics on stable prefix
      - Optional simulated crash/kill at kill_at_step (e.g. step 25)
    """
    client, active_model = _client_and_model(model)
    loaded_tool_names: set[str] = (
        {"tool_search", "get_order", "check_stock", "search_catalog", "update_scratchpad", "customer_memory", "read_tool_blob", "list_test_orders"}
        if tools_on_demand
        else {t["function"]["name"] for t in CORE_TOOL_SCHEMAS}
    )

    write_scratchpad(f"Goal: {prompt[:160]}", mode="overwrite")

    messages: list[dict[str, Any]] = [
        {"role": "system", "content": STABLE_SYSTEM_PROMPT},
        {"role": "user", "content": f"Step 1 Goal (keep in mind throughout): {prompt}"},
    ]

    seen_calls: set[str] = set()
    total_tokens = 0
    steps_used = 0
    final_answer = ""
    stop_reason = "completed"

    for step in range(1, max_steps + 1):
        if kill_at_step is not None and step == kill_at_step:
            write_scratchpad(f"Interrupted at step {step} while working on: {prompt[:100]}", mode="append")
            stop_reason = f"killed_at_step_{step}"
            final_answer = f"Process stopped at step {step}. Scratchpad (notes.md) and persisted customer memory remain intact."
            record_step_breakdown({
                "step": step,
                "stop_reason": stop_reason,
                "tokens_used": 0,
            })
            if debug:
                print(f"  [step {step}] KILLED at step {step}; notes.md preserved.")
            break

        steps_used = step
        check_budget(min_needed=40)

        # Compact context when message history grows past threshold
        if len(json.dumps(messages)) > compact_after_chars and len(messages) > 5:
            messages = compact_messages(messages, pinned_goal=prompt, keep_recent=4)
            if debug:
                print(f"  [step {step}] COMPACTED context (goal & notes.md preserved)")

        active_tools = get_schemas_by_names(loaded_tool_names) if tools_on_demand else CORE_TOOL_SCHEMAS
        breakdown = _estimate_breakdown(STABLE_SYSTEM_PROMPT, active_tools, messages, tool_out_chars=0)

        extra_headers = {"X-Prompt-Cache": "enabled"} if prompt_caching else {}
        resp = None
        for attempt in range(1, 4):
            try:
                resp = client.chat.completions.create(
                    model=active_model,
                    messages=messages,
                    tools=active_tools if active_tools else None,
                    tool_choice="auto" if active_tools else None,
                    temperature=0.0,
                    max_tokens=max_tokens,
                    extra_headers=extra_headers or None,
                )
                break
            except Exception:
                if attempt < 3:
                    time.sleep(2 ** attempt)
                else:
                    raise

        if resp is None:
            stop_reason = "empty_response"
            break

        in_tok = resp.usage.prompt_tokens if resp.usage else max(25, sum(len(json.dumps(m)) for m in messages) // 4)
        out_tok = resp.usage.completion_tokens if resp.usage else 35
        step_tok = in_tok + out_tok

        # Estimate cached prefix tokens when prompt_caching is enabled
        cached_est = int(in_tok * 0.35) if (prompt_caching and step > 1) else 0
        total_tokens += step_tok
        record_usage(command_tag, step_tok, cached_tokens=cached_est)

        msg = resp.choices[0].message
        tool_calls = getattr(msg, "tool_calls", None) or []

        if not tool_calls:
            final_answer = (msg.content or "").strip()
            record_step_breakdown({
                "step": step,
                "mode": "FINAL",
                "tokens_used": step_tok,
                "cached_est": cached_est,
                "active_tools": len(active_tools),
                "catalog_total": total_catalog_count(),
                **breakdown,
            })
            if debug:
                print(
                    f"  [step {step}] FINAL | tok={step_tok} (sys~{breakdown['system_est']}, "
                    f"tools~{breakdown['tools_est']}, hist~{breakdown['history_est']}) | rem={get_remaining():,}"
                )
            stop_reason = "finished"
            break

        messages.append({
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
        })

        step_tool_chars = 0
        for tc in tool_calls:
            sig = f"{tc.function.name}:{tc.function.arguments}"
            if sig in seen_calls:
                dup_payload = json.dumps({"ok": False, "error": "DUPLICATE_CALL", "message": "Duplicate call skipped."})
                messages.append({"role": "tool", "tool_call_id": tc.id, "content": dup_payload})
                continue
            seen_calls.add(sig)

            raw_res, _ = execute_c9_tool(tc.function.name, tc.function.arguments, loaded_tool_names)
            hygienic = hygenize_tool_result(
                call_id=tc.id,
                tool_name=tc.function.name,
                raw_json=raw_res,
            )
            fed_content = json.dumps(hygienic)
            step_tool_chars += len(fed_content)
            messages.append({"role": "tool", "tool_call_id": tc.id, "content": fed_content})

        res_breakdown = _estimate_breakdown(STABLE_SYSTEM_PROMPT, active_tools, messages, tool_out_chars=step_tool_chars)
        record_step_breakdown({
            "step": step,
            "mode": "TOOLS",
            "tool_count": len(tool_calls),
            "tokens_used": step_tok,
            "cached_est": cached_est,
            "active_tools": len(active_tools),
            "catalog_total": total_catalog_count(),
            **res_breakdown,
        })
        if debug:
            print(
                f"  [step {step}] tools={len(tool_calls)} (loaded={len(loaded_tool_names)}/{total_catalog_count()}) "
                f"| tok={step_tok} (sys~{res_breakdown['system_est']}, tools~{res_breakdown['tools_est']}, "
                f"hist~{res_breakdown['history_est']}, res~{res_breakdown['tool_results_est']}) | rem={get_remaining():,}"
            )

    if not final_answer and get_remaining() >= 40:
        try:
            synth = client.chat.completions.create(
                model=active_model,
                messages=compact_messages(messages, pinned_goal=prompt, keep_recent=3)
                + [{"role": "user", "content": f"Provide concise final summary for: {prompt}"}],
                temperature=0.0,
                max_tokens=min(max_tokens, 130),
            )
            s_tok = (synth.usage.prompt_tokens + synth.usage.completion_tokens) if synth.usage else 50
            total_tokens += s_tok
            record_usage(command_tag, s_tok)
            final_answer = (synth.choices[0].message.content or "").strip()
        except BudgetExceededError:
            final_answer = f"Stopped on token budget after {steps_used} step(s)."

    return {
        "answer": final_answer,
        "steps_used": steps_used,
        "tokens_used": total_tokens,
        "stop_reason": stop_reason,
        "remaining_budget": get_remaining(),
    }
