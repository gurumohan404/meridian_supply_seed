from functools import lru_cache
import os
import sys
import time
from dotenv import load_dotenv
from openai import APIConnectionError, APITimeoutError, OpenAI, RateLimitError
from sentence_transformers import SentenceTransformer

from challenge_04.budget import check_budget, record_usage

load_dotenv()

DEFAULT_EMBED_MODEL = "sentence-transformers/all-MiniLM-L6-v2"

RAG_SYSTEM_PROMPT = (
    "You are Desk for Meridian Supply Co. Answer ONLY using the provided context chunks.\n"
    "Rules:\n"
    "- Every claim must carry a citation from the context, like [returns.md#1].\n"
    "- If the context does not contain the answer, reply strictly with: not in the documents\n"
    "- Do not guess, extrapolate, or use outside knowledge."
)


def get_embedding_model_name() -> str:
    return (
        os.getenv("EMBEDDING_MODEL")
        or os.getenv("ST_EMBEDDING_MODEL")
        or DEFAULT_EMBED_MODEL
    )


@lru_cache(maxsize=2)
def _load_st_model(model_name: str) -> SentenceTransformer:
    return SentenceTransformer(model_name)


def embed_texts(texts: list[str], model_name: str | None = None) -> list[list[float]]:
    """Compute local embeddings via sentence-transformers (0 API tokens, normalized for cosine similarity)."""
    if not texts:
        return []
    name = model_name or get_embedding_model_name()
    st_model = _load_st_model(name)
    vectors = st_model.encode(texts, normalize_embeddings=True, show_progress_bar=False)
    return [vec.tolist() for vec in vectors]


def get_llm_client() -> OpenAI:
    api_key = os.getenv("LLM_API_KEY") or os.getenv("OPENAI_API_KEY")
    if not api_key:
        raise ValueError("Missing LLM_API_KEY in .env")
    base_url = os.getenv("LLM_BASE_URL") or os.getenv("OPENAI_BASE_URL") or None
    return OpenAI(api_key=api_key, base_url=base_url, timeout=45.0, max_retries=0)


def get_chat_model() -> str:
    return os.getenv("LLM_MODEL") or "gpt-4o-mini"


def answer_from_chunks(
    question: str,
    chunks: list[dict],
    model: str | None = None,
    max_tokens: int = 160,
    history: list[dict[str, str]] | None = None,
    command_tag: str = "ask",
) -> tuple[str, int, int]:
    check_budget(min_needed=50)
    client = get_llm_client()
    chat_model = model or get_chat_model()

    context_blocks = []
    for c in chunks:
        trimmed_content = c["content"][:900]
        context_blocks.append(f"{c['citation']} (score={c['similarity']:.3f}):\n{trimmed_content}")
    context_text = "\n\n".join(context_blocks) if context_blocks else "(no matching chunks)"

    messages: list[dict[str, str]] = [{"role": "system", "content": RAG_SYSTEM_PROMPT}]
    if history:
        messages.extend(history[-2:])
    messages.append(
        {
            "role": "user",
            "content": f"Context:\n{context_text}\n\nQuestion: {question}",
        }
    )

    for attempt in range(1, 4):
        try:
            resp = client.chat.completions.create(
                model=chat_model,
                messages=messages,
                temperature=0.0,
                max_tokens=max_tokens,
            )
            answer = (resp.choices[0].message.content or "").strip()
            in_tok = resp.usage.prompt_tokens if resp.usage else max(1, sum(len(m["content"]) for m in messages) // 4)
            out_tok = resp.usage.completion_tokens if resp.usage else max(1, len(answer) // 4)
            record_usage(command_tag, in_tok + out_tok)
            return answer, in_tok, out_tok
        except (RateLimitError, APITimeoutError, APIConnectionError) as exc:
            if attempt < 3:
                wait = 2 ** attempt
                print(f"  [Chat retry {attempt}/3] {type(exc).__name__}, waiting {wait}s...", file=sys.stderr)
                time.sleep(wait)
            else:
                raise
    raise RuntimeError("Unreachable chat retry state")
