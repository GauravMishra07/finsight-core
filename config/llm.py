# config/llm.py
import time

from groq import APIStatusError, BadRequestError, Groq, RateLimitError
from langsmith import get_current_run_tree, traceable

from config import telemetry
from config.logger import setup_logger
from config.settings import settings

logger = setup_logger("llm")
client = Groq(api_key=settings.groq_api_key)

# Groq rate limits are per model, so on a 429 we fall through to the next one.
FALLBACK_MODELS = ["qwen/qwen3.8-27b", "openai/gpt-oss-20b"]
MAX_WAIT = 60  # free tier is 8k tokens/minute per model, so a short wait usually clears every model
JSON_TRIES = 2  # per model, for Groq's sporadic json_validate_failed


def _retry_after(e: RateLimitError) -> float:
    try:
        return float(e.response.headers.get("retry-after", MAX_WAIT))
    except (TypeError, ValueError):
        return MAX_WAIT


def _record(response, model: str, ms: float, attempts: int, wait_ms: float):
    """Token usage + list-price cost to the request's telemetry and the LangSmith run."""
    usage = getattr(response, "usage", None)
    if usage is None:  # stubbed responses in tests
        return
    details = getattr(usage, "prompt_tokens_details", None)
    cached = getattr(details, "cached_tokens", None) or 0
    actual = getattr(response, "model", None) or model
    in_cost, out_cost = telemetry.cost(actual, usage.prompt_tokens, cached, usage.completion_tokens)
    telemetry.record_llm(
        model=actual, input=usage.prompt_tokens, cached=cached, output=usage.completion_tokens,
        ms=ms, queue_ms=round((usage.queue_time or 0) * 1000), attempts=attempts,
        fallback=model != settings.default_model, wait_ms=round(wait_ms), cost=in_cost + out_cost,
    )
    run = get_current_run_tree()
    if run:
        run.set(metadata={"ls_provider": "groq", "ls_model_name": actual,
                          "node": telemetry.current_node.get(), "fallback": model != settings.default_model},
                usage_metadata={
            "input_tokens": usage.prompt_tokens, "output_tokens": usage.completion_tokens,
            "total_tokens": usage.total_tokens, "input_token_details": {"cache_read": cached},
            "input_cost": in_cost, "output_cost": out_cost, "total_cost": in_cost + out_cost,
        })


def _strip_think(response):
    """Qwen sometimes leaks '</think>' despite reasoning_format=hidden, with its answer repeated on both sides."""
    for c in getattr(response, "choices", None) or []:
        if "</think>" in (c.message.content or ""):
            before, _, after = c.message.content.rpartition("</think>")
            c.message.content = after.strip() or before.replace("<think>", "").strip()
    return response


@traceable(run_type="llm", name="groq_chat")  # no-op unless LANGSMITH_TRACING=true
def chat(**kwargs):
    """client.chat.completions.create with silent model fallback on rate limits.
    If every model is rate limited, waits for the soonest reset (<= MAX_WAIT) and tries all once more."""
    models = [settings.default_model] + [m for m in FALLBACK_MODELS if m != settings.default_model]
    attempts, wait_ms = 0, 0.0
    for attempt in range(2):
        waits, last_err = [], None
        for model in models:
            extra = {"reasoning_format": "hidden"} if model.startswith("qwen/") else {}  # keep <think> out of answers
            if model.startswith("openai/gpt-oss") and "reasoning_effort" not in kwargs:
                extra["reasoning_effort"] = "low"  # hidden reasoning is most of the billed output; medium is Groq's default
            for json_try in range(JSON_TRIES):
                attempts += 1
                t = time.perf_counter()
                try:
                    response = client.chat.completions.create(model=model, **kwargs, **extra)
                    _record(response, model, (time.perf_counter() - t) * 1000, attempts, wait_ms)
                    return _strip_think(response)
                except RateLimitError as e:
                    waits.append(_retry_after(e))
                    last_err = e
                    logger.warning(f"Rate limited on {model}, trying the next model")
                    break
                except BadRequestError as e:
                    # Models sometimes return empty output in JSON mode at random; a plain retry usually succeeds.
                    if "json_validate_failed" not in str(e):
                        raise
                    last_err = e
                    logger.warning(f"{model} returned invalid JSON (try {json_try + 1}/{JSON_TRIES})")
                except APIStatusError as e:
                    # 413: this one request is bigger than the model's tokens-per-minute limit (qwen's is 7k), so
                    # waiting can't help (not added to waits); the next model's limit may fit it.
                    if e.status_code != 413:
                        raise
                    last_err = e
                    logger.warning(f"Request too large for {model}'s rate limit, trying the next model")
                    break
        if attempt == 0 and waits and min(waits) <= MAX_WAIT:
            logger.warning(f"All models busy; waiting {min(waits):.0f}s for the rate limit to reset")
            time.sleep(min(waits) + 1)
            wait_ms += (min(waits) + 1) * 1000
        else:
            break
    raise last_err
