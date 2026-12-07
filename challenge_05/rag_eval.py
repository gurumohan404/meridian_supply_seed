import json
import os
from pathlib import Path
from dotenv import load_dotenv
from openai import OpenAI

from challenge_05.budget import check_budget, get_remaining, record_usage
from challenge_05.golden_set import load_golden_set
from challenge_05.retriever import retrieve

load_dotenv()

SYSTEM_PROMPT = (
    "You are Desk for Meridian Supply Co. Answer ONLY using the provided context chunks.\n"
    "Rules:\n"
    "- Every claim must carry a citation such as [01_returns_and_rma.md#1].\n"
    "- When documents conflict or have a newer effective date, state the newer effective date clearly.\n"
    "- If the answer is not in the context, reply strictly: not in the documents"
)


def _get_llm() -> tuple[OpenAI, str]:
    api_key = os.getenv("LLM_API_KEY") or os.getenv("OPENAI_API_KEY")
    if not api_key:
        raise ValueError("Missing LLM_API_KEY in .env")
    base_url = os.getenv("LLM_BASE_URL") or os.getenv("OPENAI_BASE_URL") or None
    model = os.getenv("LLM_MODEL") or "gpt-4o-mini"
    return OpenAI(api_key=api_key, base_url=base_url, timeout=45.0, max_retries=1), model


def answer_question(
    question: str,
    chunks: list[dict],
    model: str | None = None,
    max_tokens: int = 160,
    command_tag: str = "ask",
) -> str:
    check_budget(min_needed=50)
    client, default_model = _get_llm()
    active_model = model or default_model

    ctx = "\n\n".join(f"{c['citation']} (eff={c.get('effective_date','')}): {c['content'][:750]}" for c in chunks)
    resp = client.chat.completions.create(
        model=active_model,
        messages=[
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": f"Context:\n{ctx}\n\nQuestion: {question}"},
        ],
        temperature=0.0,
        max_tokens=max_tokens,
    )
    used = resp.usage.total_tokens if resp.usage else max(20, (len(ctx) + len(question)) // 4)
    record_usage(command_tag, used)
    return (resp.choices[0].message.content or "").strip()


def evaluate_retrieval_stage(stage: str, sample_limit: int = 40) -> dict:
    """
    0-token retrieval evaluation (Recall@5 and MRR) across the golden set.
    """
    golden = load_golden_set()[:sample_limit]
    if not golden:
        return {"stage": stage, "recall_at_5": 0.0, "mrr": 0.0, "count": 0}

    recalls = []
    rr_list = []

    for item in golden:
        expected = set(item.get("expected_chunk_ids", []))
        retrieved, _ = retrieve(item["question"], stage=stage, top_k=5)
        ret_ids = [c["chunk_id"] for c in retrieved]

        hit = any(cid in expected for cid in ret_ids)
        recalls.append(1.0 if hit else 0.0)

        rr = 0.0
        for rank, cid in enumerate(ret_ids, start=1):
            if cid in expected:
                rr = 1.0 / rank
                break
        rr_list.append(rr)

    return {
        "stage": stage,
        "count": len(golden),
        "recall_at_5": round(sum(recalls) / len(recalls), 4),
        "mrr": round(sum(rr_list) / len(rr_list), 4),
    }


def judge_faithfulness(question: str, context_chunks: list[dict], answer: str, model: str | None = None) -> float:
    """
    Token-budgeted LLM faithfulness judge returning a score in [0.0, 1.0].
    """
    if not answer:
        return 0.0
    if "not in the documents" in answer.lower() and not context_chunks:
        return 1.0
    try:
        check_budget(min_needed=50)
    except Exception:
        return 0.5

    client, default_model = _get_llm()
    active_model = model or default_model
    ctx_brief = " | ".join(f"{c['citation']}: {c['content'][:250]}" for c in context_chunks[:3])
    resp = client.chat.completions.create(
        model=active_model,
        messages=[
            {"role": "system", "content": "Score if the answer is supported by context with citations. Reply ONLY a number 0.0 to 1.0."},
            {"role": "user", "content": f"Context: {ctx_brief}\nAnswer: {answer[:300]}"},
        ],
        temperature=0.0,
        max_tokens=12,
    )
    used = resp.usage.total_tokens if resp.usage else 40
    record_usage("eval-judge", used)
    raw = (resp.choices[0].message.content or "").strip()
    try:
        val = float(raw.split()[0])
        return max(0.0, min(1.0, val))
    except Exception:
        return 0.5


def run_ablation(
    output_json: Path = Path("challenge_05/outputs/ablation.json"),
    sample_limit: int = 40,
    judge_samples: int = 5,
    model: str | None = None,
) -> list[dict]:
    """
    Runs progressive retrieval ablation across all stages:
      baseline -> hybrid -> rerank -> rewrite -> full
    Keeps LLM judge calls small (default 5 questions) so total Challenge 5 usage stays well within 10k tokens.
    """
    stages = ["baseline", "hybrid", "rerank", "rewrite", "full"]
    golden = load_golden_set()[:sample_limit]
    table_rows: list[dict] = []

    for st in stages:
        m = evaluate_retrieval_stage(st, sample_limit=sample_limit)
        faith_scores = []
        if judge_samples > 0 and get_remaining() >= 120:
            for item in golden[:judge_samples]:
                chunks, _ = retrieve(item["question"], stage=st, top_k=5)
                try:
                    ans = answer_question(item["question"], chunks, model=model, max_tokens=110, command_tag="ablation")
                    score = judge_faithfulness(item["question"], chunks, ans, model=model)
                    faith_scores.append(score)
                except Exception:
                    break

        row = {
            "stage": st,
            "recall_at_5": m["recall_at_5"],
            "mrr": m["mrr"],
            "faithfulness": round(sum(faith_scores) / len(faith_scores), 3) if faith_scores else None,
        }
        table_rows.append(row)

    output_json.parent.mkdir(parents=True, exist_ok=True)
    output_json.write_text(json.dumps(table_rows, indent=2), encoding="utf-8")

    print("\n=== CHALLENGE 5 ABLATION TABLE ===")
    print(f"{'Stage':<12} | {'Recall@5':>8} | {'MRR':>8} | {'Faithfulness':>12}")
    print("-" * 52)
    for r in table_rows:
        f_str = f"{r['faithfulness']:.3f}" if r["faithfulness"] is not None else "n/a"
        print(f"{r['stage']:<12} | {r['recall_at_5']:>8.4f} | {r['mrr']:>8.4f} | {f_str:>12}")
    print("====================================\n")
    return table_rows
