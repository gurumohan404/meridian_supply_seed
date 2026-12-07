# Used for challenge 1 with ask questions

# from dataclasses import dataclass
# import sys
# import time
# import httpx
# from openai import APIConnectionError, APITimeoutError, OpenAI, RateLimitError

# from desk.config import SYSTEM_PROMPT, estimate_cost, get_api_key, get_base_url


# @dataclass
# class LLMResponse:
#     text: str
#     model: str
#     input_tokens: int
#     output_tokens: int
#     latency_s: float
#     estimated_cost_usd: float | None


# def ask_once(
#     question: str,
#     model: str,
#     temperature: float | None = None,
#     timeout_s: float = 30.0,
#     max_attempts: int = 3,
#     simulate_429: bool = False,
# ) -> LLMResponse:
#     """Send a single request to the LLM with retry and exponential backoff."""
#     client = OpenAI(
#         api_key=get_api_key(),
#         base_url=get_base_url(),
#         timeout=timeout_s,
#         max_retries=0,  # Disabled so our explicit retry loop handles backoff visibly
#     )

#     last_error: Exception | None = None

#     for attempt in range(1, max_attempts + 1):
#         start = time.perf_counter()
#         try:
#             if simulate_429:
#                 dummy_request = httpx.Request("POST", "https://api.example.com/v1/chat/completions")
#                 dummy_response = httpx.Response(429, request=dummy_request)
#                 raise RateLimitError(
#                     "Simulated 429 Too Many Requests",
#                     response=dummy_response,
#                     body=None,
#                 )

#             kwargs: dict = {
#                 "model": model,
#                 "messages": [
#                     {"role": "system", "content": SYSTEM_PROMPT},
#                     {"role": "user", "content": question},
#                 ],
#             }
#             if temperature is not None:
#                 kwargs["temperature"] = temperature

#             completion = client.chat.completions.create(**kwargs)
#             latency_s = time.perf_counter() - start

#             text = completion.choices[0].message.content or ""
#             usage = completion.usage
#             input_tokens = usage.prompt_tokens if usage else 0
#             output_tokens = usage.completion_tokens if usage else 0
#             cost = estimate_cost(model, input_tokens, output_tokens)

#             return LLMResponse(
#                 text=text.strip(),
#                 model=model,
#                 input_tokens=input_tokens,
#                 output_tokens=output_tokens,
#                 latency_s=latency_s,
#                 estimated_cost_usd=cost,
#             )

#         except (RateLimitError, APITimeoutError, APIConnectionError) as exc:
#             last_error = exc
#             if attempt < max_attempts:
#                 backoff_s = 2 ** (attempt - 1)  # 1s, 2s
#                 print(
#                     f"[Attempt {attempt}/{max_attempts}] Request failed ({type(exc).__name__}). "
#                     f"Retrying in {backoff_s}s...",
#                     file=sys.stderr,
#                 )
#                 time.sleep(backoff_s)
#             else:
#                 raise RuntimeError(
#                     f"Request failed after {max_attempts} attempts due to {type(exc).__name__}: {exc}"
#                 ) from exc

#     raise RuntimeError(f"Unexpected failure: {last_error}")





# Used for challenge 2 for chat conversation with history and context


from collections.abc import Callable
from dataclasses import dataclass
import sys
import time
import httpx
from openai import APIConnectionError, APITimeoutError, OpenAI, RateLimitError

from desk.config import SYSTEM_PROMPT, estimate_cost, get_api_key, get_base_url


@dataclass
class LLMResponse:
    text: str
    model: str
    input_tokens: int
    output_tokens: int
    latency_s: float
    estimated_cost_usd: float | None


def approx_tokens(text: str) -> int:
    """Rough token estimate (~4 chars per token) used for windowing and fallback metrics."""
    return max(1, len(text) // 4) if text else 0


def approx_messages_tokens(messages: list[dict[str, str]]) -> int:
    return sum(approx_tokens(m.get("content", "")) + 4 for m in messages)


def _make_client(timeout_s: float) -> OpenAI:
    return OpenAI(
        api_key=get_api_key(),
        base_url=get_base_url(),
        timeout=timeout_s,
        max_retries=0,  # Explicit retry loop handles backoff visibly
    )


def ask_once(
    question: str,
    model: str,
    temperature: float | None = None,
    timeout_s: float = 30.0,
    max_attempts: int = 3,
    simulate_429: bool = False,
) -> LLMResponse:
    """Send a single request to the LLM with retry and exponential backoff."""
    client = _make_client(timeout_s)
    last_error: Exception | None = None

    for attempt in range(1, max_attempts + 1):
        start = time.perf_counter()
        try:
            if simulate_429:
                dummy_request = httpx.Request("POST", "https://api.example.com/v1/chat/completions")
                dummy_response = httpx.Response(429, request=dummy_request)
                raise RateLimitError(
                    "Simulated 429 Too Many Requests",
                    response=dummy_response,
                    body=None,
                )

            kwargs: dict = {
                "model": model,
                "messages": [
                    {"role": "system", "content": SYSTEM_PROMPT},
                    {"role": "user", "content": question},
                ],
            }
            if temperature is not None:
                kwargs["temperature"] = temperature

            completion = client.chat.completions.create(**kwargs)
            latency_s = time.perf_counter() - start

            text = completion.choices[0].message.content or ""
            usage = completion.usage
            input_tokens = usage.prompt_tokens if usage else approx_messages_tokens(kwargs["messages"])
            output_tokens = usage.completion_tokens if usage else approx_tokens(text)
            actual_model = getattr(completion, "model", None) or model
            cost = estimate_cost(actual_model, input_tokens, output_tokens)

            return LLMResponse(
                text=text.strip(),
                model=actual_model,
                input_tokens=input_tokens,
                output_tokens=output_tokens,
                latency_s=latency_s,
                estimated_cost_usd=cost,
            )

        except (RateLimitError, APITimeoutError, APIConnectionError) as exc:
            last_error = exc
            if attempt < max_attempts:
                backoff_s = 2 ** (attempt - 1)
                print(
                    f"[Attempt {attempt}/{max_attempts}] Request failed ({type(exc).__name__}). "
                    f"Retrying in {backoff_s}s...",
                    file=sys.stderr,
                )
                time.sleep(backoff_s)
            else:
                raise RuntimeError(
                    f"Request failed after {max_attempts} attempts due to {type(exc).__name__}: {exc}"
                ) from exc

    raise RuntimeError(f"Unexpected failure: {last_error}")


def stream_chat(
    messages: list[dict[str, str]],
    model: str,
    on_token: Callable[[str], None],
    temperature: float | None = None,
    timeout_s: float = 60.0,
    max_attempts: int = 3,
) -> LLMResponse:
    """Send a full message list and stream tokens via on_token(chunk)."""
    client = _make_client(timeout_s)
    last_error: Exception | None = None

    for attempt in range(1, max_attempts + 1):
        start = time.perf_counter()
        chunks: list[str] = []
        input_tokens: int | None = None
        output_tokens: int | None = None
        actual_model = model

        try:
            kwargs: dict = {
                "model": model,
                "messages": messages,
                "stream": True,
                "stream_options": {"include_usage": True},
            }
            if temperature is not None:
                kwargs["temperature"] = temperature

            stream = client.chat.completions.create(**kwargs)

            for event in stream:
                if getattr(event, "model", None):
                    actual_model = event.model

                if getattr(event, "usage", None):
                    input_tokens = event.usage.prompt_tokens
                    output_tokens = event.usage.completion_tokens

                if event.choices:
                    delta = event.choices[0].delta
                    content = getattr(delta, "content", None)
                    if content:
                        chunks.append(content)
                        on_token(content)

            latency_s = time.perf_counter() - start
            full_text = "".join(chunks).strip()

            # Fallback if provider omitted usage on stream
            if input_tokens is None:
                input_tokens = approx_messages_tokens(messages)
            if output_tokens is None:
                output_tokens = approx_tokens(full_text)

            cost = estimate_cost(actual_model, input_tokens, output_tokens)

            return LLMResponse(
                text=full_text,
                model=actual_model,
                input_tokens=input_tokens,
                output_tokens=output_tokens,
                latency_s=latency_s,
                estimated_cost_usd=cost,
            )

        except (RateLimitError, APITimeoutError, APIConnectionError) as exc:
            last_error = exc
            if attempt < max_attempts and not chunks:
                backoff_s = 2 ** (attempt - 1)
                print(
                    f"\n[Attempt {attempt}/{max_attempts}] Request failed ({type(exc).__name__}). "
                    f"Retrying in {backoff_s}s...",
                    file=sys.stderr,
                )
                time.sleep(backoff_s)
            else:
                raise RuntimeError(
                    f"Stream failed after {attempt} attempt(s) due to {type(exc).__name__}: {exc}"
                ) from exc

    raise RuntimeError(f"Unexpected failure: {last_error}")