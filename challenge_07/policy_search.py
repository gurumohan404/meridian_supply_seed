from pathlib import Path
import re


def search_policies(query: str, policies_dir: Path = Path("data/policies"), top_k: int = 4) -> dict:
    q = (query or "").strip()
    if not q:
        return {"ok": False, "error": "EMPTY_QUERY", "message": "query is required."}
    if not policies_dir.exists():
        return {"ok": False, "error": "POLICIES_NOT_FOUND", "message": f"Missing {policies_dir}."}

    terms = [t.lower() for t in re.findall(r"[a-z0-9\-]{2,}", q)]
    scored: list[tuple[int, str, str, str]] = []

    for md_path in sorted(policies_dir.glob("*.md")):
        raw = md_path.read_text(encoding="utf-8", errors="replace")
        sections = re.split(r"(?=^#{1,3}\s+)", raw, flags=re.MULTILINE)
        for idx, sec in enumerate(sections, start=1):
            clean = sec.strip()
            if not clean:
                continue
            low = clean.lower()
            score = sum(low.count(t) for t in terms)
            eff_m = re.search(r"\*\*Effective:\*\*\s*([0-9]{4}-[0-9]{2}-[0-9]{2})", clean)
            eff = eff_m.group(1) if eff_m else "2025-01-01"
            if score > 0:
                scored.append((score, eff, f"[{md_path.name}#{idx}]", clean[:750]))

    scored.sort(key=lambda x: (x[0], x[1]), reverse=True)
    hits = [
        {"citation": cit, "effective_date": eff, "score": sc, "snippet": snip}
        for sc, eff, cit, snip in scored[: max(1, min(int(top_k), 6))]
    ]
    return {"ok": True, "query": q, "results": hits}
