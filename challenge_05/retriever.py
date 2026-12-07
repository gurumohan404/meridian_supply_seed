from functools import lru_cache
import os
import re
from dotenv import load_dotenv
from openai import OpenAI
from sentence_transformers import CrossEncoder, SentenceTransformer

from challenge_05.budget import check_budget, record_usage
from challenge_05.db import fetch_all_chunks, search_dense, search_lex_fts

load_dotenv()

DEFAULT_ST_MODEL = "sentence-transformers/all-MiniLM-L6-v2"
DEFAULT_CE_MODEL = "cross-encoder/ms-marco-MiniLM-L-6-v2"


@lru_cache(maxsize=2)
def _get_st_model(name: str = DEFAULT_ST_MODEL) -> SentenceTransformer:
    return SentenceTransformer(name)


@lru_cache(maxsize=2)
def _get_cross_encoder(name: str = DEFAULT_CE_MODEL) -> CrossEncoder | None:
    try:
        return CrossEncoder(name)
    except Exception:
        return None


def embed_query(text: str, st_model_name: str = DEFAULT_ST_MODEL) -> list[float]:
    vec = _get_st_model(st_model_name).encode([text], normalize_embeddings=True, show_progress_bar=False)[0]
    return vec.tolist()


def rewrite_query(question: str, history: list[dict[str, str]] | None, model: str | None = None) -> str:
    """
    Rewrite vague/anaphoric follow-ups (like 'what about for bulk?') into a standalone query
    using minimal tokens. Falls back cleanly if no chat history is present or budget is tight.
    """
    q = question.strip()
    if not history:
        return q
    # Only call LLM if query looks underspecified / follow-up
    vague_markers = ("what about", "how about", "and for", "that", "it", "they", "them", "bulk", "more")
    if len(q.split()) > 8 and not any(m in q.lower() for m in vague_markers):
        return q

    try:
        check_budget(min_needed=60)
    except Exception:
        last_user = next((h["content"] for h in reversed(history) if h["role"] == "user"), "")
        return f"{last_user} - {q}".strip(" -")

    api_key = os.getenv("LLM_API_KEY") or os.getenv("OPENAI_API_KEY")
    base_url = os.getenv("LLM_BASE_URL") or os.getenv("OPENAI_BASE_URL") or None
    chat_model = model or os.getenv("LLM_MODEL") or "gpt-4o-mini"
    if not api_key:
        return q

    recent = history[-4:]
    hist_str = "\n".join(f"{m['role']}: {m['content'][:140]}" for m in recent)
    client = OpenAI(api_key=api_key, base_url=base_url, timeout=30.0, max_retries=1)
    resp = client.chat.completions.create(
        model=chat_model,
        messages=[
            {"role": "system", "content": "Rewrite the follow-up into one standalone search query. Output only the query."},
            {"role": "user", "content": f"History:\n{hist_str}\nFollow-up: {q}"},
        ],
        temperature=0.0,
        max_tokens=45,
    )
    used = resp.usage.total_tokens if resp.usage else 60
    record_usage("rewrite", used)
    rewritten = (resp.choices[0].message.content or "").strip().strip('"')
    return rewritten or q


def _rrf_fuse(dense_hits: list[dict], lex_hits: list[dict], k: int = 60) -> list[dict]:
    scores: dict[str, float] = {}
    by_id: dict[str, dict] = {}

    for rank, item in enumerate(dense_hits, start=1):
        cid = item["chunk_id"]
        by_id[cid] = dict(item)
        scores[cid] = scores.get(cid, 0.0) + 1.0 / (k + rank)

    for rank, item in enumerate(lex_hits, start=1):
        cid = item["chunk_id"]
        if cid not in by_id:
            by_id[cid] = dict(item)
        scores[cid] = scores.get(cid, 0.0) + 1.0 / (k + rank)

    merged = []
    for cid, sc in scores.items():
        row = by_id[cid]
        row["rrf_score"] = sc
        merged.append(row)

    merged.sort(key=lambda r: r["rrf_score"], reverse=True)
    return merged


def _rerank_candidates(query: str, candidates: list[dict], top_n: int = 5) -> list[dict]:
    if not candidates:
        return []
    ce = _get_cross_encoder()
    if ce is not None:
        pairs = [(query, c["content"][:700]) for c in candidates]
        ce_scores = ce.predict(pairs)
        for c, s in zip(candidates, ce_scores):
            c["rerank_score"] = float(s)
        candidates.sort(key=lambda r: r["rerank_score"], reverse=True)
        return candidates[:top_n]

    # Deterministic lexical + RRF fallback if CrossEncoder weights aren't cached offline
    q_terms = set(re.findall(r"[a-z0-9\-]{2,}", query.lower()))
    for c in candidates:
        c_terms = set(re.findall(r"[a-z0-9\-]{2,}", c["content"].lower()))
        overlap = len(q_terms & c_terms) / max(1, len(q_terms))
        c["rerank_score"] = c.get("rrf_score", 0.0) + 0.25 * overlap
    candidates.sort(key=lambda r: r["rerank_score"], reverse=True)
    return candidates[:top_n]


def _prefer_latest_effective_date(chunks: list[dict], query: str) -> list[dict]:
    """
    Prefer chunks from the latest effective_date when policies conflict/update,
    unless the user explicitly asks about legacy/historical/both documents.
    """
    if not chunks:
        return []
    q_low = query.lower()
    explicit_history = any(tok in q_low for tok in ("legacy", "history", "historical", "conflict", "disagree", "compare", "both"))
    if explicit_history:
        return chunks

    # Boost chunks with newer effective_date while preserving relevance order
    def _sort_key(c: dict) -> tuple[str, float]:
        eff = c.get("effective_date") or "1900-01-01"
        base = c.get("rerank_score", c.get("rrf_score", c.get("score", 0.0)))
        return (eff, float(base))

    # Only re-order within top window when similarity/rank is close
    top_eff = max((c.get("effective_date") or "1900-01-01") for c in chunks)
    boosted = []
    for c in chunks:
        row = dict(c)
        eff = row.get("effective_date") or "1900-01-01"
        base = float(row.get("rerank_score", row.get("rrf_score", row.get("score", 0.0))))
        if eff == top_eff:
            row["effective_boosted"] = True
            row["final_score"] = base + 0.05
        else:
            row["effective_boosted"] = False
            row["final_score"] = base
        boosted.append(row)

    boosted.sort(key=lambda r: r["final_score"], reverse=True)
    return boosted


def retrieve(
    question: str,
    stage: str = "full",
    top_k: int = 5,
    history: list[dict[str, str]] | None = None,
    model: str | None = None,
) -> tuple[list[dict], str]:
    """
    Stages:
      - baseline: dense top-k only
      - hybrid: dense top-20 + FTS/BM25 top-20 merged via RRF -> top-k
      - rerank: hybrid top-20 -> cross-encoder rerank -> top-k
      - rewrite: query rewrite + hybrid + rerank -> top-k
      - full: rewrite + hybrid + rerank + metadata latest effective_date preference -> top-k
    Returns (chunks, effective_query).
    """
    eff_query = rewrite_query(question, history=history, model=model) if stage in ("rewrite", "full") else question
    q_vec = embed_query(eff_query)

    if stage == "baseline":
        hits = search_dense(q_vec, limit=top_k)
        return hits[:top_k], eff_query

    dense_20 = search_dense(q_vec, limit=20)
    lex_20 = search_lex_fts(eff_query, limit=20)
    fused_20 = _rrf_fuse(dense_20, lex_20, k=60)[:20]

    if stage == "hybrid":
        return fused_20[:top_k], eff_query

    reranked_5 = _rerank_candidates(eff_query, fused_20, top_n=max(top_k, 5))
    if stage == "rerank" or stage == "rewrite":
        return reranked_5[:top_k], eff_query

    # full: metadata effective_date preference
    final_chunks = _prefer_latest_effective_date(reranked_5, query=eff_query)
    return final_chunks[:top_k], eff_query
