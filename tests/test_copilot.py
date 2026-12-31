# tests/test_copilot.py — offline: the copilot's tool loop with a stubbed LLM and filing search.
# Run: .venv/Scripts/python -m tests.test_copilot
import json
from types import SimpleNamespace as NS

import httpx
from groq import BadRequestError

from src.agents import copilot


def reply(content="", calls=()):
    tool_calls = [NS(id=f"c{i}", function=NS(name=n, arguments=json.dumps(a))) for i, (n, a) in enumerate(calls)]
    return NS(choices=[NS(message=NS(content=content, tool_calls=tool_calls or None))])


def run(outcomes, peers=""):
    """outcomes: one per LLM call (an exception is raised). Returns (answer, results, chat kwargs, searches)."""
    seen, searches, it = [], [], iter(outcomes)

    def chat(**kw):
        seen.append({**kw, "messages": list(kw["messages"])})
        o = next(it)
        if isinstance(o, Exception):
            raise o
        return o

    real = copilot.chat, copilot.search_filing
    copilot.chat = chat
    copilot.search_filing = lambda tenant, q: searches.append((tenant, q)) or [f"passage about {q}"]
    try:
        answer, results = copilot.answer([{"role": "user", "content": "q"}], "MSFT__1", peers)
    finally:
        copilot.chat, copilot.search_filing = real
    return answer, results, seen, searches


def test_answers_directly_without_tools():
    answer, results, seen, _ = run([reply("Revenue was $1.")])
    assert answer == "Revenue was $1." and results == [] and len(seen) == 1
    assert [t["function"]["name"] for t in seen[0]["tools"]] == ["search_filing", "calculate"]  # no peers offered


def test_searches_and_calculates_then_answers():
    answer, results, seen, searches = run([
        reply(calls=[("search_filing", {"query": "debt maturities"}), ("calculate", {"expression": "(12 - 10) / 10 * 100"})]),
        reply("Debt grew **20%**."),
    ])
    assert answer == "Debt grew **20%**."
    assert searches == [("MSFT__1", "debt maturities")]
    assert results == ["[F1] passage about debt maturities", "20"]
    msgs = seen[1]["messages"]  # second call saw the assistant tool calls and both results
    assert msgs[1]["role"] == "assistant" and len(msgs[1]["tool_calls"]) == 2
    assert [m["content"] for m in msgs[2:]] == ["[F1] passage about debt maturities", "20"]
    assert msgs[2]["tool_call_id"] == "c0"


def test_searches_continue_the_excerpt_numbering():
    real, passages = copilot.search_filing, ["a", "b"]
    copilot.search_filing = lambda tenant, q: ["b", "new"]
    try:
        out = copilot._run_tool("search_filing", {"query": "q"}, "T", "", passages)
    finally:
        copilot.search_filing = real
    assert out == "[F2] b\n...\n[F3] new" and passages == ["a", "b", "new"]  # a repeat keeps its number


def test_rounds_are_bounded():
    loop = reply(calls=[("search_filing", {"query": "x"})])
    answer, _, seen, searches = run([loop] * copilot.MAX_TOOL_ROUNDS + [reply("final")])
    assert answer == "final" and len(searches) == copilot.MAX_TOOL_ROUNDS
    assert [s.get("tool_choice") for s in seen] == ["auto"] * copilot.MAX_TOOL_ROUNDS + [None]
    assert "tools" not in seen[-1]  # last call can't call tools (gpt-oss ignores tool_choice="none")
    assert seen[-1]["messages"][-1]["content"].startswith("Answer now")


def test_malformed_tool_call_falls_back_to_plain_answer():
    err = BadRequestError("tool_use_failed", response=httpx.Response(400, request=httpx.Request("POST", "https://x")), body=None)
    answer, _, seen, _ = run([err, reply("plain")])
    assert answer == "plain" and "tools" not in seen[1]
    assert seen[1]["messages"] == [{"role": "user", "content": "q"}]  # no nudge: no tool results yet


def test_peers_tool_only_when_given():
    answer, results, seen, _ = run([reply(calls=[("get_peers", {})]), reply("ok")], peers='[{"name":"Alphabet"}]')
    assert "get_peers" in [t["function"]["name"] for t in seen[0]["tools"]]
    assert results == ['[{"name":"Alphabet"}]']


def test_calculate_is_safe():
    assert copilot.calculate("(331.8 - 245.1) / 245.1 * 100") == "35.3733"
    assert copilot.calculate("1,000 * 2") == "2000"
    assert copilot.calculate("2 ** 10") == "1024"
    for bad in ("__import__('os').system('x')", "9 ** 9 ** 9", "a + 1", "1 / 0", "open('f')", "x" * 400):
        assert copilot.calculate(bad).startswith("error"), bad


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
    print("copilot: all checks passed")
