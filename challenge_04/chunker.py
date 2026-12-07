from dataclasses import dataclass
import hashlib
from pathlib import Path


@dataclass
class Chunk:
    chunk_id: str
    source_file: str
    chunk_index: int
    citation: str
    content: str
    approx_tokens: int


def approx_tokens(text: str) -> int:
    return max(1, len(text) // 4) if text else 0


def split_text_fixed(text: str, chunk_tokens: int = 500, overlap_tokens: int = 50) -> list[str]:
    """
    Split text into fixed-size chunks (~500 tokens, ~50 tokens overlap).
    """
    words = text.split()
    if not words:
        return []

    step_words = max(50, int((chunk_tokens - overlap_tokens) * 0.75))
    window_words = max(step_words + 10, int(chunk_tokens * 0.75))

    chunks: list[str] = []
    start = 0
    while start < len(words):
        end = min(len(words), start + window_words)
        piece = " ".join(words[start:end]).strip()
        if piece:
            chunks.append(piece)
        if end >= len(words):
            break
        start += step_words
    return chunks


def load_policy_chunks(
    policies_dir: Path,
    chunk_tokens: int = 500,
    overlap_tokens: int = 50,
    max_files: int | None = None,
) -> list[Chunk]:
    if not policies_dir.exists():
        raise FileNotFoundError(f"Policies directory not found: {policies_dir}")

    md_files = sorted(policies_dir.glob("*.md"))
    if max_files is not None:
        md_files = md_files[:max_files]

    all_chunks: list[Chunk] = []
    for path in md_files:
        raw = path.read_text(encoding="utf-8", errors="replace").strip()
        parts = split_text_fixed(raw, chunk_tokens=chunk_tokens, overlap_tokens=overlap_tokens)
        for idx, piece in enumerate(parts, start=1):
            digest = hashlib.sha256(f"{path.name}:{idx}:{piece}".encode("utf-8")).hexdigest()[:16]
            all_chunks.append(
                Chunk(
                    chunk_id=digest,
                    source_file=path.name,
                    chunk_index=idx,
                    citation=f"[{path.name}#{idx}]",
                    content=piece,
                    approx_tokens=approx_tokens(piece),
                )
            )
    return all_chunks
