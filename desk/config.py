# Used for challenge 1 with ask questions


# import os
# from dotenv import load_dotenv

# load_dotenv()

# SYSTEM_PROMPT = (
#     "You are Desk, an internal operations and customer support assistant for "
#     "Meridian Supply Co., an industrial parts and equipment distributor. "
#     "Answer questions clearly, concisely, and professionally."
# )

# # Estimated pricing per 1M tokens (USD): (input_price, output_price)
# MODEL_PRICING_PER_1M: dict[str, tuple[float, float]] = {
#     "gpt-4o-mini": (0.15, 0.60),
#     "gpt-4o": (2.50, 10.00),
#     "gemini-2.5-flash": (0.15, 0.60),
#     "gemini-2.5-pro": (1.25, 10.00),
# }


# def get_api_key() -> str:
#     key = os.getenv("LLM_API_KEY") or os.getenv("OPENAI_API_KEY")
#     if not key:
#         raise ValueError(
#             "Missing API key. Set LLM_API_KEY (or OPENAI_API_KEY) in your environment or .env file."
#         )
#     return key


# def get_default_model() -> str:
#     return os.getenv("LLM_MODEL") or os.getenv("OPENAI_MODEL") or "gpt-4o-mini"


# def get_base_url() -> str | None:
#     return os.getenv("LLM_BASE_URL") or os.getenv("OPENAI_BASE_URL") or None


# def estimate_cost(model: str, input_tokens: int, output_tokens: int) -> float | None:
#     """Return estimated USD cost for the call, or None if model pricing is unknown."""
#     if model.endswith(":free"): 
#         return 0.0
#     for known_model, (in_rate, out_rate) in MODEL_PRICING_PER_1M.items():
#         if model.startswith(known_model):
#             return (input_tokens / 1_000_000) * in_rate + (output_tokens / 1_000_000) * out_rate
#     return None



# Used for challenge 2 for chat conversation with history and context

import os
from pathlib import Path
from dotenv import load_dotenv

load_dotenv()

SYSTEM_PROMPT = (
    "You are Desk, an internal operations and customer support assistant for "
    "Meridian Supply Co., an industrial parts and equipment distributor.\n"
    "Tone: clear, concise, grounded, and professional.\n"
    "Rules:\n"
    "- Answer directly without filler.\n"
    "- If you do not know something—especially Meridian-specific policies, "
    "order statuses, stock levels, or prices you have not been given—explicitly "
    "say you don't know instead of guessing or inventing details."
)

SESSIONS_DIR = Path("sessions")
DEFAULT_MAX_HISTORY_TOKENS = int(os.getenv("DESK_MAX_HISTORY_TOKENS", "4000"))

# Estimated pricing per 1M tokens (USD): (input_price, output_price)
MODEL_PRICING_PER_1M: dict[str, tuple[float, float]] = {
    "gpt-4o-mini": (0.15, 0.60),
    "gpt-4o": (2.50, 10.00),
    "gemini-2.5-flash": (0.15, 0.60),
    "gemini-2.5-pro": (1.25, 10.00),
}


def get_api_key() -> str:
    key = os.getenv("LLM_API_KEY") or os.getenv("OPENAI_API_KEY")
    if not key:
        raise ValueError(
            "Missing API key. Set LLM_API_KEY (or OPENAI_API_KEY) in your environment or .env file."
        )
    return key


def get_default_model() -> str:
    return os.getenv("LLM_MODEL") or os.getenv("OPENAI_MODEL") or "gpt-4o-mini"


def get_base_url() -> str | None:
    return os.getenv("LLM_BASE_URL") or os.getenv("OPENAI_BASE_URL") or None


def estimate_cost(model: str, input_tokens: int, output_tokens: int) -> float | None:
    """Return estimated USD cost for the call, or None if model pricing is unknown."""
    if model.endswith(":free") or model == "openrouter/free":
        return 0.0
    for known_model, (in_rate, out_rate) in MODEL_PRICING_PER_1M.items():
        if model.startswith(known_model):
            return (input_tokens / 1_000_000) * in_rate + (output_tokens / 1_000_000) * out_rate
    return None