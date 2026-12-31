# tests/test_llm.py — offline: config.llm.chat retries and falls back with a stubbed Groq client.
from types import SimpleNamespace as NS

import httpx
from groq import APIStatusError, BadRequestError, RateLimitError

from config import llm

REQ = httpx.Request("POST", "https://api.groq.com")


def bad_json():
    return BadRequestError("json_validate_failed", response=httpx.Response(400, request=REQ), body=None)


def rate_limited():
    return RateLimitError("429", response=httpx.Response(429, request=REQ, headers={"retry-after": "0"}), body=None)


def run(outcomes):
    """outcomes: one per call; an exception is raised, anything else is returned. Returns (result, models called)."""
    calls, it = [], iter(outcomes)

    def create(model, **_):
        calls.append(model)
        o = next(it)
        if isinstance(o, Exception):
            raise o
        return o

    llm.client.chat.completions.create = create
    try:
        return llm.chat(messages=[]), calls
    except Exception as e:
        return e, calls


def test_leaked_think_tag_is_stripped():
    # Real qwen refusals: the answer twice, with a stray closing tag between.
    reply = lambda text: NS(choices=[NS(message=NS(content=text))])
    for text in ("No.\n</think>\n\nNo.", "<think>hm</think>No.", "No.\n</think>", "No."):
        res, _ = run([reply(text)])
        assert res.choices[0].message.content == "No.", text
    assert run([reply(None)])[0].choices[0].message.content is None  # tool-call replies have no content


def test_json_failure_retries_same_model():
    res, calls = run([bad_json(), "ok"])
    assert res == "ok" and calls[0] == calls[1] == llm.settings.default_model


def test_json_failure_twice_falls_back():
    res, calls = run([bad_json(), bad_json(), "ok"])
    assert res == "ok" and calls[2] != calls[0]


def test_rate_limit_skips_retry_on_same_model():
    res, calls = run([rate_limited(), "ok"])
    assert res == "ok" and calls[1] != calls[0]


def test_other_bad_request_raises():
    other = BadRequestError("context too long", response=httpx.Response(400, request=REQ), body=None)
    res, calls = run([other])
    assert res is other and len(calls) == 1


def test_too_large_for_rate_limit_falls_back():
    # Groq 413: one request over a model's tokens-per-minute limit; the next model must get it, without waiting.
    too_big = lambda: APIStatusError("413", response=httpx.Response(413, request=REQ), body=None)
    res, calls = run([rate_limited(), too_big(), "ok"])
    assert res == "ok" and len(set(calls)) == 3
    res, calls = run([too_big()] * 3)  # every model too small: the error surfaces, no second round
    assert isinstance(res, APIStatusError) and len(calls) == 3


def test_other_status_error_raises():
    err = APIStatusError("500", response=httpx.Response(500, request=REQ), body=None)
    res, calls = run([err])
    assert res is err and len(calls) == 1


def test_reasoning_effort_only_for_gpt_oss():
    sent = []

    def create(model, **kw):
        sent.append((model, kw.get("reasoning_effort")))
        if len(sent) == 1:
            raise rate_limited()
        return "ok"

    llm.client.chat.completions.create = create
    saved = llm.settings.default_model, llm.FALLBACK_MODELS
    llm.settings.default_model, llm.FALLBACK_MODELS = "openai/gpt-oss-120b", ["qwen/qwen3.8-27b"]
    try:
        llm.chat(messages=[])
    finally:
        llm.settings.default_model, llm.FALLBACK_MODELS = saved
    assert sent == [("openai/gpt-oss-120b", "low"), ("qwen/qwen3.8-27b", None)]


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
    print("llm: all checks passed")
