from pathlib import Path
import re


def search_policies(query: str, policies_dir: Path = Path("data/policies"), top_k: int = 4) -> dict:
    """
    Keyword + snippet policy search over data/policies/*.md (0 API tokens, no external DB required).
    """
    q = (query or "").strip()
    if not q:
        return {"ok": False, "error": "EMPTY_QUERY", "message": "Provide a policy search query."}
    if not policies_dir.exists():
        return {"ok": False, "error": "POLICIES_NOT_FOUND", "message": f"Directory '{policies_dir}' not found."}

    terms = [t.lower() for t in re.findall(r"[a-z0-9\-]{2,}", q)]
    scored: list[tuple[int, str, str, str]] = []

    for md_path in sorted(policies_dir.glob("*.md")):
        raw = md_path.read_text(encoding="utf-8", errors="replace")
        sections = re.split(r"(?=^#{1,3}\s+)", raw, flags=re.MULTILINE)
        for idx, sec in enumerate(sections, start=1):
            sec_clean = sec.strip()
            if not sec_clean:
                continue
            low = sec_clean.lower()
            score = sum(low.count(t) for t in terms)
            # Small boost for newer effective date headers
            eff_match = re.search(r"\*\*Effective:\*\*\s*([0-9]{4}-[0-9]{2}-[0-9]{2})", sec_clean)
            eff_date = eff_match.group(1) if eff_match else "2025-01-01"
            if score > 0:
                scored.append((score, eff_date, f"[{md_path.name}#{idx}]", sec_clean[:850]))

    scored.sort(key=lambda item: (item[0], item[1]), reverse=True)
    hits = [
        {"citation": cit, "effective_date": eff, "score": sc, "snippet": snip}
        for sc, eff, cit, snip in scored[: max(1, min(int(top_k), 8))]
    ]
    return {"ok": True, "query": q, "results": hits}
