import json
import os
from pathlib import Path
import sys
import time
from dotenv import load_dotenv
from openai import APIConnectionError, APITimeoutError, BadRequestError, OpenAI, RateLimitError
from pydantic import ValidationError

from challenge_03.budget import BudgetExceededError, check_budget, get_remaining, record_usage
from challenge_03.schema import OrderRequest

load_dotenv()

SYSTEM_PROMPT = (
    "Extract JSON matching OrderRequest: "
    "{customer, order_id, intent(order|status|complaint|return|other), "
    "secondary_intents[], line_items[{sku,description,quantity,unit}], "
    "requested_date, urgency(low|normal|high|urgent), confidence(0-1)}. "
    "Use integers for quantity, null if missing. Return JSON only."
)

MODEL_PRICING: dict[str, tuple[float, float]] = {
    "gpt-4o-mini": (0.15, 0.60),
    "gpt-4o": (2.50, 10.00),
    "gemini-2.5-flash": (0.15, 0.60),
    "gemini-2.5-pro": (1.25, 10.00),
    "llama-3.1-8b-instant": (0.05, 0.08),
    "llama-3.3-70b-versatile": (0.59, 0.79),
}


def get_client() -> OpenAI:
    api_key = os.getenv("LLM_API_KEY") or os.getenv("OPENAI_API_KEY")
    if not api_key:
        raise ValueError("Missing LLM_API_KEY in .env")
    base_url = os.getenv("LLM_BASE_URL") or os.getenv("OPENAI_BASE_URL") or None
    return OpenAI(api_key=api_key, base_url=base_url, timeout=45.0, max_retries=0)


def get_default_model() -> str:
    return os.getenv("LLM_MODEL") or "gpt-4o-mini"


def estimate_cost(model: str, in_tok: int, out_tok: int) -> float:
    if model.endswith(":free") or model == "openrouter/free":
        return 0.0
    for name, (in_rate, out_rate) in MODEL_PRICING.items():
        if name in model:
            return (in_tok / 1_000_000) * in_rate + (out_tok / 1_000_000) * out_rate
    return 0.0


def _strip_fences(raw: str) -> str:
    text = raw.strip()
    if text.startswith("```"):
        lines = text.splitlines()
        if lines and lines[0].startswith("```"):
            lines = lines[1:]
        if lines and lines[-1].strip() == "```":
            lines = lines[:-1]
        text = "\n".join(lines).strip()
    return text


def _call_structured(
    client: OpenAI,
    model: str,
    messages: list[dict[str, str]],
    max_tokens: int,
    command_tag: str,
    max_api_retries: int = 3,
) -> tuple[str, int, int]:
    check_budget(min_needed=50)
    schema = OrderRequest.model_json_schema()
    response_format: dict | None = {
        "type": "json_schema",
        "json_schema": {"name": "OrderRequest", "schema": schema, "strict": False},
    }

    for attempt in range(1, max_api_retries + 1):
        try:
            kwargs: dict = {
                "model": model,
                "messages": messages,
                "temperature": 0.0,
                "max_tokens": max_tokens,
                "extra_body": {"reasoning": {"effort": "none"}},
            }
            if response_format is not None:
                kwargs["response_format"] = response_format

            resp = client.chat.completions.create(**kwargs)
            msg = resp.choices[0].message
            content = (msg.content or "").strip()

            # Some reasoning models put text in reasoning/reasoning_content if content is blank
            if not content:
                content = (
                    getattr(msg, "reasoning_content", None)
                    or getattr(msg, "reasoning", None)
                    or ""
                ).strip()

            in_tok = resp.usage.prompt_tokens if resp.usage else max(1, sum(len(m["content"]) for m in messages) // 4)
            out_tok = resp.usage.completion_tokens if resp.usage else max(1, len(content) // 4)
            record_usage(command_tag, in_tok, out_tok)
            return content, in_tok, out_tok

        except BadRequestError:
            if isinstance(response_format, dict) and response_format.get("type") == "json_schema":
                response_format = {"type": "json_object"}
                continue
            if response_format is not None:
                response_format = None
                continue
            raise

        except (RateLimitError, APITimeoutError, APIConnectionError) as exc:
            if attempt < max_api_retries:
                wait = 2 ** attempt
                print(f"  [API retry {attempt}/{max_api_retries}] {type(exc).__name__}, waiting {wait}s...", file=sys.stderr)
                time.sleep(wait)
            else:
                raise

    raise RuntimeError("Unreachable API retry state")

def extract_email(
    client: OpenAI,
    model: str,
    email_text: str,
    command_tag: str = "extract",
    max_tokens: int = 250,
    max_repair_attempts: int = 2,
) -> dict:
    trimmed_email = email_text.strip()[:1200]
    messages = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": trimmed_email},
    ]

    total_in = 0
    total_out = 0
    last_error = ""
    raw_output = ""

    for attempt in range(max_repair_attempts + 1):
        raw_output, in_tok, out_tok = _call_structured(
            client=client,
            model=model,
            messages=messages,
            max_tokens=max_tokens,
            command_tag=command_tag,
        )
        total_in += in_tok
        total_out += out_tok

        try:
            parsed = json.loads(_strip_fences(raw_output))
            validated = OrderRequest.model_validate(parsed)
            return {
                "status": "ok",
                "attempts": attempt + 1,
                "data": validated.model_dump(),
                "input_tokens": total_in,
                "output_tokens": total_out,
                "cost_usd": estimate_cost(model, total_in, total_out),
            }
        except (json.JSONDecodeError, ValidationError) as exc:
            last_error = str(exc)[:300]
            if attempt < max_repair_attempts and get_remaining() >= 150:
                messages.append({"role": "assistant", "content": raw_output})
                messages.append(
                    {
                        "role": "user",
                        "content": f"Fix JSON error: {last_error}. Return valid JSON only.",
                    }
                )
            else:
                break

    return {
        "status": "needs_review",
        "attempts": max_repair_attempts + 1,
        "error": last_error,
        "raw_output": raw_output,
        "input_tokens": total_in,
        "output_tokens": total_out,
        "cost_usd": estimate_cost(model, total_in, total_out),
    }


def resolve_email_files(
    emails_dir: Path,
    gold_path: Path | None = None,
    only_labeled: bool = False,
    files: list[str] | None = None,
    limit: int | None = None,
) -> list[Path]:
    """Select exact email files to process so small runs always cover the labeled test cases."""
    if files:
        selected = [emails_dir / name for name in files if (emails_dir / name).exists()]
    elif only_labeled and gold_path and gold_path.exists():
        gold = json.loads(gold_path.read_text(encoding="utf-8"))
        names = [g["email_file"] for g in gold if g.get("intent") and g["intent"] != "TODO"]
        selected = [emails_dir / name for name in names if (emails_dir / name).exists()]
    else:
        selected = sorted(emails_dir.glob("*.eml"))

    if limit is not None:
        selected = selected[:limit]
    return selected


def batch_extract(
    emails_dir: Path,
    results_path: Path,
    review_path: Path,
    model: str | None = None,
    gold_path: Path | None = None,
    only_labeled: bool = False,
    files: list[str] | None = None,
    limit: int | None = None,
    max_tokens: int = 250,
    delay_s: float = 1.0,
    resume: bool = True,
    command_tag: str = "extract",
) -> dict:
    client = get_client()
    active_model = model or get_default_model()

    results_path.parent.mkdir(parents=True, exist_ok=True)
    review_path.parent.mkdir(parents=True, exist_ok=True)

    processed_files: set[str] = set()
    if resume:
        for p in (results_path, review_path):
            if p.exists():
                for line in p.read_text(encoding="utf-8").splitlines():
                    if line.strip():
                        processed_files.add(json.loads(line)["email_file"])

    email_files = resolve_email_files(
        emails_dir=emails_dir,
        gold_path=gold_path,
        only_labeled=only_labeled,
        files=files,
        limit=limit,
    )
    if not email_files:
        raise FileNotFoundError(f"No matching .eml files found in {emails_dir}")

    ok_count = 0
    review_count = 0
    skipped_count = 0

    for idx, email_path in enumerate(email_files, start=1):
        if resume and email_path.name in processed_files:
            skipped_count += 1
            continue

        try:
            check_budget(min_needed=100)
        except BudgetExceededError as exc:
            print(f"\n[STOP] {exc}")
            break

        print(f"[{idx}/{len(email_files)}] {email_path.name} ({active_model})...", end=" ", flush=True)
        email_text = email_path.read_text(encoding="utf-8", errors="replace")

        try:
            outcome = extract_email(
                client=client,
                model=active_model,
                email_text=email_text,
                command_tag=command_tag,
                max_tokens=max_tokens,
            )
        except BudgetExceededError as exc:
            print(f"\n[STOP] {exc}")
            break
        except Exception as exc:
            outcome = {
                "status": "needs_review",
                "attempts": 1,
                "error": f"API error: {exc}",
                "raw_output": "",
                "input_tokens": 0,
                "output_tokens": 0,
                "cost_usd": 0.0,
            }

        record = {"email_file": email_path.name, "model": active_model, **outcome}
        if outcome["status"] == "ok":
            ok_count += 1
            with results_path.open("a", encoding="utf-8") as f:
                f.write(json.dumps(record, ensure_ascii=False) + "\n")
            print(
                f"OK (tok={outcome['input_tokens']}+{outcome['output_tokens']}, "
                f"rem={get_remaining():,})"
            )
        else:
            review_count += 1
            with review_path.open("a", encoding="utf-8") as f:
                f.write(json.dumps(record, ensure_ascii=False) + "\n")
            print(f"NEEDS_REVIEW ({outcome['error'][:70]})")

        if delay_s > 0 and idx < len(email_files):
            time.sleep(delay_s)

    summary = {
        "model": active_model,
        "selected_files": [p.name for p in email_files],
        "ok": ok_count,
        "needs_review": review_count,
        "skipped": skipped_count,
        "remaining_global_tokens": get_remaining(),
    }
    print(f"\nBatch done: {json.dumps(summary)}")
    return summary
