import json
import os
import time
from typing import Any

from dotenv import load_dotenv
from openai import OpenAI

from challenge_10.budget import BudgetExceededError, check_budget, get_remaining, record_usage
from challenge_10.harness import (
    append_session_event,
    discover_skills_index,
    evaluate_permission,
    load_project_instructions,
    load_session_events,
    load_skill_body,
    run_on_stop_hook,
    run_post_tool_hooks,
    run_pre_tool_hooks,
    run_sandbox_python,
)
from challenge_10.store import check_stock, cleanup_test_orders, get_order, list_orders

load_dotenv()

TOOL_SCHEMAS: list[dict[str, Any]] = [
    {
        "type": "function",
        "function": {
            "name": "get_order",
            "description": "Read order details by order_id.",
            "parameters": {
                "type": "object",
                "properties": {"order_id": {"type": "string"}},
                "required": ["order_id"],
                "additionalProperties": False,
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "list_orders",
            "description": "List orders in SQLite (optionally excluding test orders).",
            "parameters": {
                "type": "object",
                "properties": {"include_test": {"type": "boolean", "default": True}},
                "additionalProperties": False,
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "check_stock",
            "description": "Check stock availability and restock ETA for a SKU.",
            "parameters": {
                "type": "object",
                "properties": {"sku": {"type": "string"}},
                "required": ["sku"],
                "additionalProperties": False,
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "cleanup_test_orders",
            "description": "Delete synthetic test orders (gated by permission policy).",
            "parameters": {"type": "object", "properties": {}, "additionalProperties": False},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "issue_refund",
            "description": "Issue a refund in INR for an order (gated by amount rules: >5000 ask, >10000 deny).",
            "parameters": {
                "type": "object",
                "properties": {
                    "order_id": {"type": "string"},
                    "amount_inr": {"type": "number"},
                },
                "required": ["order_id", "amount_inr"],
                "additionalProperties": False,
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "run_sandbox_python",
            "description": "Execute Python code inside isolated workspace sandbox (no home dir or network access).",
            "parameters": {
                "type": "object",
                "properties": {"code": {"type": "string"}},
                "required": ["code"],
                "additionalProperties": False,
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "load_skill",
            "description": "Load full instructions from a skill folder (e.g. 'delay-apology', 'monthly-order-report').",
            "parameters": {
                "type": "object",
                "properties": {"skill_name": {"type": "string"}},
                "required": ["skill_name"],
                "additionalProperties": False,
            },
        },
    },
]


def _exec_raw(name: str, args: dict[str, Any]) -> dict[str, Any]:
    if name == "get_order":
        return get_order(str(args.get("order_id", "")))
    if name == "list_orders":
        return list_orders(bool(args.get("include_test", True)))
    if name == "check_stock":
        return check_stock(str(args.get("sku", "")))
    if name == "cleanup_test_orders":
        return cleanup_test_orders()
    if name == "issue_refund":
        oid = str(args.get("order_id", "")).strip().upper()
        amt = float(args.get("amount_inr", 0))
        return {"ok": True, "order_id": oid, "refund_inr": amt, "status": "refund_recorded_within_policy"}
    if name == "run_sandbox_python":
        return run_sandbox_python(str(args.get("code", "")))
    if name == "load_skill":
        return load_skill_body(str(args.get("skill_name", "")))
    return {"ok": False, "error": "UNKNOWN_TOOL", "message": f"Unknown tool '{name}'."}


def run_harness_agent(
    prompt: str,
    session_id: str = "sess_default",
    resume: bool = False,
    permission_mode: str = "ask-on-write",
    interactive_ask: bool = False,
    kill_at_step: int | None = None,
    model: str | None = None,
    max_steps: int = 6,
    max_tokens: int = 150,
    debug: bool = False,
    command_tag: str = "run",
) -> dict[str, Any]:
    api_key = os.getenv("LLM_API_KEY") or os.getenv("OPENAI_API_KEY")
    if not api_key:
        raise ValueError("Missing LLM_API_KEY in .env")
    base_url = os.getenv("LLM_BASE_URL") or os.getenv("OPENAI_BASE_URL") or None
    active_model = model or os.getenv("LLM_MODEL") or "gpt-4o-mini"

    agents_md = load_project_instructions()
    skills_idx = discover_skills_index()
    skills_one_line = "\n".join(f"- {s['name']}: {s['one_line']}" for s in skills_idx) or "(none)"

    sys_prompt = (
        "You are Desk for Meridian Supply Co. running inside the Challenge 10 Harness.\n"
        f"Available skills (load via load_skill when relevant):\n{skills_one_line}\n\n"
        f"Project instructions:\n{agents_md[:600]}"
    )

    prev_events = load_session_events(session_id) if resume else []
    start_step = 1
    messages: list[dict[str, Any]] = [
        {"role": "system", "content": sys_prompt},
        {"role": "user", "content": prompt},
    ]

    if resume and prev_events:
        last_step = max((int(e.get("step", 0)) for e in prev_events if "step" in e), default=0)
        start_step = last_step + 1
        prior_summary = "; ".join(
            f"step {e.get('step')}: {e.get('tool', e.get('event'))} -> {str(e.get('outcome', ''))[:80]}"
            for e in prev_events[-6:]
        )
        messages.append({
            "role": "user",
            "content": f"Resuming session '{session_id}' from step {start_step}. Prior log: {prior_summary}. Complete remaining steps and verify.",
        })
        if debug:
            print(f"  [session resume] '{session_id}' loaded {len(prev_events)} prior event(s), continuing at step {start_step}")

    append_session_event(session_id, {"event": "session_start", "resume": resume, "prompt": prompt[:140]})

    client = OpenAI(api_key=api_key, base_url=base_url, timeout=45.0, max_retries=0)
    total_tokens = 0
    steps_ran = 0
    checks_ran: list[str] = []
    final_answer = ""
    stop_reason = "completed"

    for step in range(start_step, start_step + max_steps):
        steps_ran += 1
        if kill_at_step is not None and step == kill_at_step:
            append_session_event(session_id, {"step": step, "event": "simulated_kill_sig9", "outcome": "killed_mid_run"})
            stop_reason = f"killed_at_step_{step}"
            final_answer = f"Simulated SIGKILL at step {step}; session log saved at challenge_10/outputs/sessions/{session_id}.jsonl."
            if debug:
                print(f"  [step {step}] KILLED mid-run; run --resume {session_id} to continue.")
            break

        check_budget(min_needed=40)
        resp = None
        for attempt in range(1, 4):
            try:
                resp = client.chat.completions.create(
                    model=active_model,
                    messages=messages,
                    tools=TOOL_SCHEMAS,
                    tool_choice="auto",
                    temperature=0.0,
                    max_tokens=max_tokens,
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
        out_tok = resp.usage.completion_tokens if resp.usage else 40
        step_tok = in_tok + out_tok
        total_tokens += step_tok
        record_usage(command_tag, step_tok)

        msg = resp.choices[0].message
        tool_calls = getattr(msg, "tool_calls", None) or []

        if not tool_calls:
            final_answer = (msg.content or "").strip()
            append_session_event(session_id, {"step": step, "event": "assistant_final", "tokens": step_tok, "outcome": final_answer[:120]})
            stop_reason = "finished"
            if debug:
                print(f"  [step {step}] FINAL | tokens={step_tok} | rem={get_remaining():,}")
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

        for tc in tool_calls:
            t_name = tc.function.name
            try:
                raw_args = json.loads(tc.function.arguments or "{}")
                if not isinstance(raw_args, dict):
                    raw_args = {}
            except Exception:
                raw_args = {}

            _, clean_args, _ = run_pre_tool_hooks(t_name, raw_args)
            decision, reason = evaluate_permission(
                t_name,
                clean_args,
                mode=permission_mode,
                interactive_ask=interactive_ask,
            )

            if decision != "allow":
                gate_payload = json.dumps({"ok": False, "permission": decision, "reason": reason})
                hooked_out = run_post_tool_hooks(t_name, gate_payload)
                messages.append({"role": "tool", "tool_call_id": tc.id, "content": hooked_out})
                append_session_event(
                    session_id,
                    {"step": step, "tool": t_name, "permission": decision, "outcome": reason},
                )
                if debug:
                    print(f"  [step {step}] {t_name} -> PERMISSION={decision.upper()} ({reason})")
                if decision == "ask" and not interactive_ask:
                    stop_reason = f"permission_gate_ask:{t_name}"
                continue

            raw_result = _exec_raw(t_name, clean_args)
            if t_name in ("get_order", "check_stock", "list_orders", "run_sandbox_python"):
                checks_ran.append(t_name)
            hooked_out = run_post_tool_hooks(t_name, json.dumps(raw_result))
            messages.append({"role": "tool", "tool_call_id": tc.id, "content": hooked_out})
            append_session_event(
                session_id,
                {"step": step, "tool": t_name, "permission": "allow", "outcome": hooked_out[:120]},
            )
            if debug:
                print(f"  [step {step}] {t_name} -> ALLOWED & EXECUTED | tokens={step_tok}")

        if stop_reason.startswith("permission_gate_ask:") and not final_answer:
            final_answer = f"Stopped at permission gate ({stop_reason}). Approval required before continuing."
            break

    stop_hook_info = run_on_stop_hook(draft_order_id="MS-10422", checks_ran=checks_ran)

    return {
        "session_id": session_id,
        "answer": final_answer,
        "steps_ran": steps_ran,
        "tokens_used": total_tokens,
        "stop_reason": stop_reason,
        "self_verified": stop_hook_info.get("self_verified", False),
        "remaining_budget": get_remaining(),
    }
