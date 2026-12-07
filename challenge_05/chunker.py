import csv
from dataclasses import dataclass, field
import hashlib
from pathlib import Path
import re


@dataclass
class DocChunk:
    chunk_id: str
    source_file: str
    chunk_index: int
    citation: str
    title: str
    section: str
    effective_date: str
    content: str
    metadata: dict = field(default_factory=dict)


def _extract_effective_date(text: str, filename: str) -> str:
    m = re.search(r"\*\*Effective:\*\*\s*([0-9]{4}-[0-9]{2}-[0-9]{2})", text)
    if m:
        return m.group(1)
    m2 = re.search(r"([0-9]{4}-[0-9]{2}-[0-9]{2})", text)
    if m2:
        return m2.group(1)
    if "legacy" in filename.lower():
        return "2024-08-01"
    return "2025-01-01"


def _extract_title(text: str, fallback: str) -> str:
    for line in text.splitlines():
        s = line.strip()
        if s.startswith("# "):
            return s[2:].strip()
    return fallback


def _split_markdown_structure_aware(
    raw_text: str,
    source_file: str,
    max_words: int = 380,
) -> list[tuple[str, str, str]]:
    """
    Structure-aware splitter:
    - Splits on markdown headings (# / ## / ###)
    - Keeps contiguous markdown table blocks intact
    - Prepends a compact context header (Title | Section | Effective) to each chunk
    Returns list of (section_name, effective_date, formatted_chunk_text).
    """
    title = _extract_title(raw_text, source_file)
    eff_date = _extract_effective_date(raw_text, source_file)

    lines = raw_text.splitlines()
    blocks: list[tuple[str, str, bool]] = []  # (section, block_text, is_table)
    current_section = "Overview"
    buf: list[str] = []
    in_table = False

    def flush_buf(is_tbl: bool) -> None:
        nonlocal buf
        joined = "\n".join(buf).strip()
        if joined:
            blocks.append((current_section, joined, is_tbl))
        buf = []

    for line in lines:
        stripped = line.strip()
        heading_match = re.match(r"^(#{1,4})\s+(.+)$", stripped)
        is_table_line = stripped.startswith("|") and "|" in stripped[1:]

        if heading_match:
            flush_buf(in_table)
            in_table = False
            current_section = heading_match.group(2).strip()
            buf.append(stripped)
            continue

        if is_table_line and not in_table:
            flush_buf(False)
            in_table = True
            buf.append(stripped)
        elif not is_table_line and in_table and stripped == "":
            flush_buf(True)
            in_table = False
        elif not is_table_line and in_table and not stripped.startswith("|"):
            flush_buf(True)
            in_table = False
            buf.append(stripped)
        else:
            buf.append(stripped)

    flush_buf(in_table)

    chunks_out: list[tuple[str, str, str]] = []
    idx = 0
    for sec, block_text, is_tbl in blocks:
        header = f"[Doc: {title} | Section: {sec} | Effective: {eff_date}]"
        if is_tbl or len(block_text.split()) <= max_words:
            idx += 1
            chunks_out.append((sec, eff_date, f"{header}\n{block_text}"))
        else:
            words = block_text.split()
            step = max(80, max_words - 40)
            start = 0
            while start < len(words):
                end = min(len(words), start + max_words)
                part = " ".join(words[start:end]).strip()
                if part:
                    idx += 1
                    chunks_out.append((sec, eff_date, f"{header}\n{part}"))
                if end >= len(words):
                    break
                start += step

    return chunks_out


def load_chunks(
    policies_dir: Path,
    catalog_csv: Path | None = None,
    pdf_path: Path | None = None,
    include_catalog: bool = False,
    max_policy_files: int | None = None,
) -> list[DocChunk]:
    if not policies_dir.exists():
        raise FileNotFoundError(f"Policies directory not found: {policies_dir}")

    md_files = sorted(policies_dir.glob("*.md"))
    if max_policy_files is not None:
        md_files = md_files[:max_policy_files]

    all_chunks: list[DocChunk] = []

    for path in md_files:
        raw = path.read_text(encoding="utf-8", errors="replace").strip()
        parsed = _split_markdown_structure_aware(raw, path.name)
        for c_idx, (sec, eff_date, content) in enumerate(parsed, start=1):
            digest = hashlib.sha256(f"{path.name}:{c_idx}:{content}".encode("utf-8")).hexdigest()[:16]
            all_chunks.append(
                DocChunk(
                    chunk_id=digest,
                    source_file=path.name,
                    chunk_index=c_idx,
                    citation=f"[{path.name}#{c_idx}]",
                    title=_extract_title(raw, path.name),
                    section=sec,
                    effective_date=eff_date,
                    content=content,
                    metadata={"doc_type": "policy", "effective_date": eff_date, "section": sec},
                )
            )

    if include_catalog and catalog_csv and catalog_csv.exists():
        with catalog_csv.open(encoding="utf-8", errors="replace") as f:
            rows = list(csv.DictReader(f))
        # Group catalog in compact batches so SKUs remain searchable & structured
        batch_size = 20
        for b_num, start in enumerate(range(0, len(rows), batch_size), start=1):
            batch = rows[start : start + batch_size]
            lines = ["[Doc: Meridian Product Catalog | Section: SKU Table | Effective: 2025-01-01]"]
            for r in batch:
                sku = (r.get("sku") or "").strip()
                name = (r.get("name") or r.get("description") or "").strip()
                cat = (r.get("category") or "").strip()
                price = (r.get("price") or r.get("unit_price") or "").strip()
                unit = (r.get("unit") or "").strip()
                lines.append(f"- SKU: {sku} | Name: {name} | Category: {cat} | Price: {price} | Unit: {unit}")
            content = "\n".join(lines)
            digest = hashlib.sha256(f"{catalog_csv.name}:{b_num}:{content}".encode("utf-8")).hexdigest()[:16]
            all_chunks.append(
                DocChunk(
                    chunk_id=digest,
                    source_file=catalog_csv.name,
                    chunk_index=b_num,
                    citation=f"[{catalog_csv.name}#{b_num}]",
                    title="Meridian Product Catalog",
                    section="SKU Table",
                    effective_date="2025-01-01",
                    content=content,
                    metadata={"doc_type": "catalog", "effective_date": "2025-01-01", "section": "SKU Table"},
                )
            )

    if pdf_path and pdf_path.exists():
        pdf_text = _extract_pdf_text(pdf_path)
        if pdf_text.strip():
            parsed = _split_markdown_structure_aware(pdf_text, pdf_path.name)
            for p_idx, (sec, eff_date, content) in enumerate(parsed, start=1):
                digest = hashlib.sha256(f"{pdf_path.name}:{p_idx}:{content}".encode("utf-8")).hexdigest()[:16]
                all_chunks.append(
                    DocChunk(
                        chunk_id=digest,
                        source_file=pdf_path.name,
                        chunk_index=p_idx,
                        citation=f"[{pdf_path.name}#{p_idx}]",
                        title=pdf_path.stem,
                        section=sec,
                        effective_date=eff_date,
                        content=content,
                        metadata={"doc_type": "pdf", "effective_date": eff_date, "section": sec},
                    )
                )

    return all_chunks


def _extract_pdf_text(pdf_path: Path) -> str:
    try:
        import pypdf  # type: ignore
        reader = pypdf.PdfReader(str(pdf_path))
        pages = []
        for i, page in enumerate(reader.pages, start=1):
            pages.append(f"## Page {i}\n{page.extract_text() or ''}")
        return "\n\n".join(pages)
    except Exception:
        pass
    try:
        import fitz  # type: ignore
        doc = fitz.open(str(pdf_path))
        pages = [f"## Page {i+1}\n{page.get_text()}" for i, page in enumerate(doc)]
        return "\n\n".join(pages)
    except Exception:
        pass
    # Fallback plain read if text-like
    return pdf_path.read_text(encoding="utf-8", errors="ignore")
