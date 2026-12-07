import argparse
from pathlib import Path
import sys

from challenge_04.budget import BudgetExceededError, get_remaining, print_status, reset_budget
from challenge_04.chunker import load_policy_chunks
from challenge_04.db import ensure_schema, search_top_k, upsert_chunks
from challenge_04.rag import answer_from_chunks, embed_texts, get_embedding_model_name


def cmd_ingest(args: argparse.Namespace) -> None:
    chunks = load_policy_chunks(
        policies_dir=args.policies_dir,
        chunk_tokens=args.chunk_tokens,
        overlap_tokens=args.overlap_tokens,
        max_files=args.max_files,
    )
    if not chunks:
        print(f"No .md files found in {args.policies_dir}")
        return

    emb_model = args.embedding_model or get_embedding_model_name()
    vectors = embed_texts([c.content for c in chunks], model_name=emb_model)
    dim = len(vectors[0])
    ensure_schema(dim=dim)

    rows = [
        (c.chunk_id, c.source_file, c.chunk_index, c.citation, c.content, vec)
        for c, vec in zip(chunks, vectors)
    ]
    inserted, updated = upsert_chunks(rows)
    print(
        f"Ingest complete ({emb_model}, dim={dim}): {len(chunks)} chunks | "
        f"inserted={inserted}, updated={updated} (idempotent) | 0 API tokens used | "
        f"LLM budget remaining={get_remaining():,}"
    )


def cmd_ask(args: argparse.Namespace) -> None:
    emb_model = args.embedding_model or get_embedding_model_name()
    q_vec = embed_texts([args.question], model_name=emb_model)[0]
    top_chunks = search_top_k(q_vec, top_k=args.top_k)

    if args.debug:
        print("\n--- Retrieved Chunks (--debug) ---")
        for i, c in enumerate(top_chunks, start=1):
            preview = " ".join(c["content"].split())[:160]
            print(f"  #{i} {c['citation']} | sim={c['similarity']:.4f} | {preview}...")
        print("----------------------------------\n")

    answer, in_tok, out_tok = answer_from_chunks(
        question=args.question,
        chunks=top_chunks,
        model=args.model,
        max_tokens=args.max_tokens,
        command_tag="ask",
    )
    print(answer)
    if args.debug:
        print(f"\n[tokens: {in_tok} in + {out_tok} out | LLM budget remaining: {get_remaining():,}]")


def cmd_chat(args: argparse.Namespace) -> None:
    emb_model = args.embedding_model or get_embedding_model_name()
    print(
        f"Challenge 4 RAG Chat (top_k={args.top_k}, embed={emb_model}, "
        f"LLM budget remaining={get_remaining():,}). Type /exit to quit.\n"
    )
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

        q_vec = embed_texts([q], model_name=emb_model)[0]
        top_chunks = search_top_k(q_vec, top_k=args.top_k)
        if args.debug:
            for c in top_chunks:
                print(f"  [debug] {c['citation']} sim={c['similarity']:.4f}")

        answer, _, _ = answer_from_chunks(
            question=q,
            chunks=top_chunks,
            model=args.model,
            max_tokens=args.max_tokens,
            history=history,
            command_tag="chat",
        )
        print(f"Desk> {answer}\n")
        history.append({"role": "user", "content": q})
        history.append({"role": "assistant", "content": answer})


def main() -> None:
    parser = argparse.ArgumentParser(
        prog="python -m challenge_04.cli",
        description="Challenge 4: Naive RAG (sentence-transformers + Docker pgvector + 8k-10k Cap)",
    )
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_ing = sub.add_parser("ingest", help="Chunk policies/, embed locally, and upsert into pgvector")
    p_ing.add_argument("--policies-dir", type=Path, default=Path("data/policies"))
    p_ing.add_argument("--chunk-tokens", type=int, default=500)
    p_ing.add_argument("--overlap-tokens", type=int, default=50)
    p_ing.add_argument("--max-files", type=int, default=None)
    p_ing.add_argument("--embedding-model", type=str, default=None)

    p_ask = sub.add_parser("ask", help="Embed question locally, fetch top 4 chunks, answer with citations")
    p_ask.add_argument("question", type=str)
    p_ask.add_argument("--top-k", type=int, default=4)
    p_ask.add_argument("--max-tokens", type=int, default=160)
    p_ask.add_argument("--model", type=str, default=None)
    p_ask.add_argument("--embedding-model", type=str, default=None)
    p_ask.add_argument("--debug", action="store_true")

    p_chat = sub.add_parser("chat", help="Interactive RAG chat")
    p_chat.add_argument("--top-k", type=int, default=4)
    p_chat.add_argument("--max-tokens", type=int, default=160)
    p_chat.add_argument("--model", type=str, default=None)
    p_chat.add_argument("--embedding-model", type=str, default=None)
    p_chat.add_argument("--debug", action="store_true")

    p_bud = sub.add_parser("budget", help="Show or reset LLM token budget (default 9,000 inside 8k-10k)")
    p_bud.add_argument("--reset", action="store_true")
    p_bud.add_argument("--limit", type=int, default=9000)

    args = parser.parse_args()
    try:
        if args.cmd == "ingest":
            cmd_ingest(args)
        elif args.cmd == "ask":
            cmd_ask(args)
        elif args.cmd == "chat":
            cmd_chat(args)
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
