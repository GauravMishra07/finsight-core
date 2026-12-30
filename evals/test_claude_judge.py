# evals/test_claude_judge.py — offline, the CLI is stubbed. Run: python -m evals.test_claude_judge
import json
import os
from types import SimpleNamespace
from unittest.mock import patch

from pydantic import BaseModel

from evals.claude_judge import ClaudeCLI


class Verdict(BaseModel):
    verdict: int


def _ask(stdout):
    with patch("subprocess.run", return_value=SimpleNamespace(stdout=stdout, stderr="boom")) as run, \
            patch.dict(os.environ, {"ANTHROPIC_API_KEY": "k"}):
        try:
            return ClaudeCLI("m").generate("p", Verdict), run
        except RuntimeError as e:
            return str(e), run


def test_parses_output_and_never_passes_an_api_key():
    out, run = _ask(json.dumps({"is_error": False, "structured_output": {"verdict": 1}}))
    assert out == Verdict(verdict=1)
    assert "ANTHROPIC_API_KEY" not in run.call_args.kwargs["env"]


def test_failures_raise_instead_of_scoring():
    assert "limit" in _ask(json.dumps({"is_error": True, "result": "usage limit reached"}))[0]
    assert "failed" in _ask(json.dumps({"is_error": False, "result": "no"}))[0]
    assert "boom" in _ask("")[0]


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
    print("claude judge: all checks passed")
