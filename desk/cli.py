# Used for challenge 1 with ask questions


# import argparse
# import sys

# from desk.config import get_default_model
# from desk.llm import ask_once


# def build_parser() -> argparse.ArgumentParser:
#     parser = argparse.ArgumentParser(
#         prog="desk",
#         description="Meridian Desk — AI operations assistant CLI",
#     )
#     subparsers = parser.add_subparsers(dest="command", required=True)

#     ask_parser = subparsers.add_parser("ask", help="Ask Desk a single question")
#     ask_parser.add_argument("question", type=str, help="The question to send to the LLM")
#     ask_parser.add_argument(
#         "--model",
#         type=str,
#         default=None,
#         help="Override the default model from LLM_MODEL",
#     )
#     ask_parser.add_argument(
#         "--temperature",
#         type=float,
#         default=None,
#         help="Sampling temperature (e.g. 0.0 for deterministic, 1.0 for creative)",
#     )
#     ask_parser.add_argument(
#         "--timeout",
#         type=float,
#         default=30.0,
#         help="Request timeout in seconds (default: 30)",
#     )
#     ask_parser.add_argument(
#         "--simulate-429",
#         action="store_true",
#         help="Simulate a 429 rate-limit error to test retry and backoff",
#     )

#     return parser


# def main() -> None:
#     parser = build_parser()
#     args = parser.parse_args()

#     if args.command == "ask":
#         model = args.model or get_default_model()
#         try:
#             result = ask_once(
#                 question=args.question,
#                 model=model,
#                 temperature=args.temperature,
#                 timeout_s=args.timeout,
#                 simulate_429=args.simulate_429,
#             )
#         except Exception as exc:
#             print(f"Error: {exc}", file=sys.stderr)
#             sys.exit(1)

#         print(result.text)
#         cost_str = (
#             f"${result.estimated_cost_usd:.6f}"
#             if result.estimated_cost_usd is not None
#             else "N/A"
#         )
#         print(
#             f"\n--- model: {result.model} | in: {result.input_tokens} tok | "
#             f"out: {result.output_tokens} tok | latency: {result.latency_s:.2f}s | "
#             f"est. cost: {cost_str} ---"
#         )


# if __name__ == "__main__":
#     main()




# Used for challenge 2 for chat conversation with history and context

import argparse
import sys

from desk.chat import run_chat
from desk.config import DEFAULT_MAX_HISTORY_TOKENS, get_default_model
from desk.llm import ask_once


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="desk",
        description="Meridian Desk — AI operations assistant CLI",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    # Challenge 1: single call
    ask_parser = subparsers.add_parser("ask", help="Ask Desk a single question")
    ask_parser.add_argument("question", type=str, help="The question to send to the LLM")
    ask_parser.add_argument("--model", type=str, default=None, help="Override LLM_MODEL")
    ask_parser.add_argument("--temperature", type=float, default=None, help="Sampling temperature")
    ask_parser.add_argument("--timeout", type=float, default=30.0, help="Request timeout (s)")
    ask_parser.add_argument("--simulate-429", action="store_true", help="Simulate a 429 error")

    # Challenge 2: interactive chat
    chat_parser = subparsers.add_parser("chat", help="Start an interactive conversation with Desk")
    chat_parser.add_argument("--model", type=str, default=None, help="Override LLM_MODEL")
    chat_parser.add_argument("--temperature", type=float, default=None, help="Sampling temperature")
    chat_parser.add_argument(
        "--max-tokens",
        type=int,
        default=DEFAULT_MAX_HISTORY_TOKENS,
        help=f"Sliding window history token limit (default: {DEFAULT_MAX_HISTORY_TOKENS})",
    )
    chat_parser.add_argument(
        "--load",
        type=str,
        default=None,
        help="Load a previously saved session by name on startup",
    )

    return parser


def main() -> None:
    parser = build_parser()
    args = parser.parse_args()
    model = args.model or get_default_model()

    if args.command == "ask":
        try:
            result = ask_once(
                question=args.question,
                model=model,
                temperature=args.temperature,
                timeout_s=args.timeout,
                simulate_429=args.simulate_429,
            )
        except Exception as exc:
            print(f"Error: {exc}", file=sys.stderr)
            sys.exit(1)

        print(result.text)
        cost_str = (
            f"${result.estimated_cost_usd:.6f}"
            if result.estimated_cost_usd is not None
            else "N/A"
        )
        print(
            f"\n--- model: {result.model} | in: {result.input_tokens} tok | "
            f"out: {result.output_tokens} tok | latency: {result.latency_s:.2f}s | "
            f"est. cost: {cost_str} ---"
        )

    elif args.command == "chat":
        run_chat(
            model=model,
            temperature=args.temperature,
            max_history_tokens=args.max_tokens,
            load_session=args.load,
        )


if __name__ == "__main__":
    main()