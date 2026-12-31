# src/agents/copilot.py
"""The chat copilot's tool loop: the model answers directly when the prompt's data covers the question, or calls
tools (search the filing again, do arithmetic, read peer data) and answers from their results."""
import ast
import json
import operator

from groq import BadRequestError

from config.llm import chat
from config.logger import setup_logger
from config.telemetry import step
from src.agents.citations import label
from src.rag.embedder import embedder
from src.rag.vector_store import vector_store

logger = setup_logger(__name__)

# Each round resends the whole prompt, and Groq's free tier is 8k tokens/minute per model: 2 rounds keeps a
# question to ~3 calls. shortcut: fixed cap, raise it if answers often stop short on paid limits.
MAX_TOOL_ROUNDS = 2
SEARCH_K = 4  # 1000-char chunks, so ~1k tokens per search
MAX_RESULT = 4000  # chars per tool result

SEARCH = {"type": "function", "function": {
    "name": "search_filing",
    "description": "Semantic and keyword search over this company's latest 10-K. Use when the excerpts in the prompt don't "
                   "cover the question. Ask a focused query, e.g. 'long-term debt maturities' or 'segment revenue'.",
    "parameters": {"type": "object", "properties": {"query": {"type": "string"}}, "required": ["query"]}}}
CALCULATE = {"type": "function", "function": {
    "name": "calculate",
    "description": "Evaluate arithmetic exactly, e.g. '(331.8 - 245.1) / 245.1 * 100'. Use it for every ratio, "
                   "growth rate, margin or difference instead of computing in your head: one call per figure, and several "
                   "calls can go in one turn. Numbers and + - * / ** % ( ) only.",
    "parameters": {"type": "object", "properties": {"expression": {"type": "string"}}, "required": ["expression"]}}}
PEERS = {"type": "function", "function": {
    "name": "get_peers",
    "description": "The report's competitors: threat level, overlap and audited SEC metrics for listed peers.",
    "parameters": {"type": "object", "properties": {}}}}

_OPS = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul, ast.Div: operator.truediv,
        ast.Pow: operator.pow, ast.Mod: operator.mod, ast.USub: operator.neg, ast.UAdd: operator.pos}


def calculate(expression: str) -> str:
    """Arithmetic only (no names, calls or attributes): the expression comes from the model."""
    def ev(n):
        if isinstance(n, ast.Constant) and type(n.value) in (int, float):
            return n.value
        if isinstance(n, ast.BinOp) and type(n.op) in _OPS:
            a, b = ev(n.left), ev(n.right)
            if isinstance(n.op, ast.Pow) and (abs(b) > 100 or abs(a) > 1e12):
                raise ValueError("exponent too large")  # 9**9**9 would hang the worker
            return _OPS[type(n.op)](a, b)
        if isinstance(n, ast.UnaryOp) and type(n.op) in _OPS:
            return _OPS[type(n.op)](ev(n.operand))
        raise ValueError("only numbers and + - * / ** % ( ) are allowed")
    try:
        if len(expression) > 300:
            raise ValueError("expression too long")
        v = ev(ast.parse(expression.replace(",", ""), mode="eval").body)
        return f"{v:.6g}" if isinstance(v, float) else str(v)
    except (ValueError, SyntaxError, ZeroDivisionError, OverflowError, TypeError) as e:
        return f"error: {e}"


@step("copilot.search_filing")
def search_filing(tenant_id: str, query: str) -> list[str]:
    matches = vector_store.search(tenant_id=tenant_id, query_embedding=embedder.embed_query(query), top_k=SEARCH_K,
                                  query=query)
    return [m["metadata"]["text"] for m in matches if m.get("metadata", {}).get("text")]


def _run_tool(name: str, args: dict, tenant_id: str, peers: str, passages: list[str]) -> str:
    if name == "search_filing" and isinstance(args.get("query"), str) and args["query"].strip():
        found = search_filing(tenant_id, args["query"][:300])
        passages += [p for p in found if p not in passages]  # numbered on from the prompt's excerpts
        return "\n...\n".join(label([p], "F", passages.index(p) + 1) for p in found) or "No matching passages."
    if name == "calculate" and isinstance(args.get("expression"), str):
        return calculate(args["expression"])
    if name == "get_peers" and peers:
        return peers
    return f"error: unknown tool or bad arguments for {name}"


def answer(messages: list, tenant_id: str, peers: str = "", passages: list[str] | None = None) -> tuple[str, list[str]]:
    """(answer, tool results). `peers`: compact peer JSON, or "" when the report has none or it's already in the
    prompt (then get_peers isn't offered). `passages`: the excerpts in the prompt as [F1], [F2]...; searches add to it. Never runs more than MAX_TOOL_ROUNDS rounds of tool calls."""
    tools = [SEARCH, CALCULATE] + ([PEERS] if peers else [])
    results: list[str] = []
    passages = [] if passages is None else passages

    def final() -> str:
        # No tools declared at all: with tool_choice="none" gpt-oss still tries to call one and Groq rejects it.
        nudge = [{"role": "user", "content": "Answer now from the results above; no more tool calls."}] if results else []
        return chat(messages=messages + nudge, temperature=0.2).choices[0].message.content or ""

    for _ in range(MAX_TOOL_ROUNDS):
        try:
            response = chat(messages=messages, temperature=0.2, tools=tools, tool_choice="auto")
        except BadRequestError as e:
            # tool_use_failed: the model wrote a malformed call. Answer from what we have instead of failing.
            if "tool_use_failed" not in str(e):
                raise
            logger.warning(f"Copilot tool call failed ({e}); answering without tools")
            return final(), results
        msg = response.choices[0].message
        calls = getattr(msg, "tool_calls", None)
        if not calls:
            return msg.content or "", results
        messages.append({"role": "assistant", "content": msg.content or "", "tool_calls": [
            {"id": c.id, "type": "function", "function": {"name": c.function.name, "arguments": c.function.arguments}}
            for c in calls]})
        for c in calls:
            try:
                args = json.loads(c.function.arguments or "{}")
            except json.JSONDecodeError:
                args = {}
            out = _run_tool(c.function.name, args if isinstance(args, dict) else {}, tenant_id, peers, passages)[:MAX_RESULT]
            logger.info(f"[Copilot] {c.function.name}({c.function.arguments}) -> {len(out)} chars")
            results.append(out)
            messages.append({"role": "tool", "tool_call_id": c.id, "content": out})
    return final(), results  # round cap reached: answer from what the tools returned
