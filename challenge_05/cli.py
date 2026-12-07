import argparse
from pathlib import Path
import sys

from challenge_05.budget import BudgetExceededError, get_remaining, print_status, reset_budget
from challenge_05.chunker import load_chunks
from challenge_05.db import ensure_schema, upsert_chunks
from challenge_05.golden_set import build_golden_set
from challenge_05.rag_eval import answer_question, run_ablation
from challenge_05.retriever import embed_query, retrieve


def cmd_ingest(args: argparse.Namespace) -> None:
    chunks = load_chunks(
        policies_dir=args.policies_dir,
        catalog_csv=args.catalog_csv,
        pdf_path=args.pdf_path,
        include_catalog=args.include_catalog,
    )
    if not chunks:
        print("No chunks built.")
        return
    vecs = [embed_query(c.content) for c in chunks]
    dim = len(vecs[0])
    ensure_schema(dim=dim)
    rows = [
        (c.chunk_id, c.source_file, c.chunk_index, c.citation, c.section, c.effective_date, c.content, v)
        for c, v in zip(chunks, vecs)
    ]
    ins, upd = upsert_chunks(rows)
    print(
        f"Ingested {len(chunks)} chunks (inserted={ins}, updated={upd}, dim={dim}) | "
        f"0 API tokens used | remaining={get_remaining():,}"
    )


def cmd_golden(args: argparse.Namespace) -> None:
    build_golden_set(target_count=args.count)


def cmd_ask(args: argparse.Namespace) -> None:
    chunks, eff_q = retrieve(args.question, stage=args.stage, top_k=args.top_k, model=args.model)
    if args.debug:
        print(f"\n--- Debug (stage={args.stage}, query={eff_q!r}) ---")
        for i, c in enumerate(chunks, start=1):
            sc = c.get("final_score", c.get("rerank_score", c.get("rrf_score", c.get("score", 0.0))))
            prev = " ".join(c["content"].split())[:140]
            print(f"  #{i} {c['citation']} [eff={c.get('effective_date','')}] score={float(sc):.4f} | {prev}...")
        print("--------------------------------------------------\n")

    ans = answer_question(args.question, chunks, model=args.model, max_tokens=args.max_tokens, command_tag="ask")
    print(ans)


def cmd_chat(args: argparse.Namespace) -> None:
    print(f"Challenge 5 RAG Chat (stage={args.stage}, remaining={get_remaining():,}). Type /exit to quit.\n")
    history: list[dict[str, str]] = []
    while True:
        try:
            q = input("You> ").strip()
        except (EOFError, KeyboardInterrupt):
            print("\nBye.")
            break
        if not q:
            continue
        if q.lower() in ("/exit", "/quit"):
            break

        chunks, eff_q = retrieve(q, stage=args.stage, top_k=args.top_k, history=history, model=args.model)
        if args.debug:
            print(f"  [rewritten={eff_q!r}]")
            for c in chunks:
                sc = c.get("final_score", c.get("rerank_score", c.get("rrf_score", c.get("score", 0.0))))
                print(f"    {c['citation']} [eff={c.get('effective_date','')}] score={float(sc):.4f}")

        ans = answer_question(q, chunks, model=args.model, max_tokens=args.max_tokens, command_tag="chat")
        print(f"Desk> {ans}\n")
        history.append({"role": "user", "content": q})
        history.append({"role": "assistant", "content": ans})


def cmd_ablation(args: argparse.Namespace) -> None:
    run_ablation(
        sample_limit=args.sample_limit,
        judge_samples=args.judge_samples,
        model=args.model,
    )
    print_status()


def main() -> None:
    parser = argparse.ArgumentParser(
        prog="python -m challenge_05.cli",
        description="Challenge 5: Advanced RAG, measured (10k Token Cap)",
    )
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_ing = sub.add_parser("ingest", help="Structure-aware chunking + local embed + pgvector upsert")
    p_ing.add_argument("--policies-dir", type=Path, default=Path("data/policies"))
    p_ing.add_argument("--catalog-csv", type=Path, default=Path("data/catalog.csv"))
    p_ing.add_argument("--pdf-path", type=Path, default=None)
    p_ing.add_argument("--include-catalog", action="store_true")

    p_gol = sub.add_parser("golden", help="Generate 40-question golden evaluation set (0 tokens)")
    p_gol.add_argument("--count", type=int, default=40)

    p_ask = sub.add_parser("ask", help="Ask a single question using staged retrieval")
    p_ask.add_argument("question", type=str)
    p_ask.add_argument("--stage", type=str, default="full", choices=["baseline", "hybrid", "rerank", "rewrite", "full"])
    p_ask.add_argument("--top-k", type=int, default=5)
    p_ask.add_argument("--max-tokens", type=int, default=150)
    p_ask.add_argument("--model", type=str, default=None)
    p_ask.add_argument("--debug", action="store_true")

    p_chat = sub.add_parser("chat", help="Multi-turn chat with query rewriting")
    p_chat.add_argument("--stage", type=str, default="full", choices=["baseline", "hybrid", "rerank", "rewrite", "full"])
    p_chat.add_argument("--top-k", type=int, default=5)
    p_chat.add_argument("--max-tokens", type=int, default=150)
    p_chat.add_argument("--model", type=str, default=None)
    p_chat.add_argument("--debug", action="store_true")

    p_abl = sub.add_parser("ablation", help="Run ablation table across baseline/hybrid/rerank/rewrite/full")
    p_abl.add_argument("--sample-limit", type=int, default=40)
    p_abl.add_argument("--judge-samples", type=int, default=4)
    p_abl.add_argument("--model", type=str, default=None)

    p_bud = sub.add_parser("budget", help="Show or reset 10,000-token cap")
    p_bud.add_argument("--reset", action="store_true")
    p_bud.add_argument("--limit", type=int, default=10000)

    args = parser.parse_args()
    try:
        if args.cmd == "ingest":
            cmd_ingest(args)
        elif args.cmd == "golden":
            cmd_golden(args)
        elif args.cmd == "ask":
            cmd_ask(args)
        elif args.cmd == "chat":
            cmd_chat(args)
        elif args.cmd == "ablation":
            cmd_ablation(args)
        elif args.cmd == "budget":
            if args.reset:
                reset_budget(limit=args.limit)
                print(f"Budget reset to 0 / {args.limit:,}.")
            print_status()
    except BudgetExceededError as exc:
        print(f"\n[BUDGET STOP] {exc}", file=sys.stderr)
        print_status()
        sys.exit(2)


if __name__ == "__main__":
    main()
