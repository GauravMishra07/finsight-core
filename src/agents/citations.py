# src/agents/citations.py
"""Source markers in generated text: [F3] a 10-K passage, [N2] a news item, [P1] a peer, [X4] an audited metric.
The model only places F/N/P markers; here code drops the ones whose source doesn't fit the sentence. X markers never
come from the model: they are added next to figures that match the SEC data (grounding.check_figures)."""
import re

from src.agents.grounding import ALIASES, _money, _series, check_figures
from src.rag.hybrid import _STOP, _tokens

MARK = re.compile(r" ?\[[FNPX]\d+\]")
# What models write: [F3], [F3, N2], 【F3】
_LOOSE = re.compile(r" ?[\[【]\s*((?:[FNPX]\d+)(?:\s*[,;]\s*[FNPX]\d+)*)\s*[\]】]")
_BOLD = re.compile(r"\*\*((?:[\[【][FNPX\d,; ]+[\]】] ?)+)\*\*")  # "**[F3]**": unbolded, or a dropped marker leaves "****"
_AFTER_STOP = re.compile(r"([.!?])((?: *\[[FNPX]\d+\])+)")
_SENTENCE = re.compile(r"(?<=[.!?])\s+(?=[A-Z\"“*])")
MAX_QUOTE = 240


def strip_markers(text: str) -> str:
    return MARK.sub("", text or "")


def label(passages: list[str], prefix: str, start: int = 1) -> str:
    """'[F1] passage' blocks for a prompt."""
    return "\n...\n".join(f"[{prefix}{i}] {p}" for i, p in enumerate(passages, start))


def _words(text: str) -> set[str]:
    return {w for w in _tokens(text) if len(w) > 3 and not w.isdigit()} - _STOP


def _quote(passage: str, wanted: set[str]) -> str:
    """The sentence or table row of the passage closest to what was claimed, verbatim (the UI links to it)."""
    lines = [s.strip(" ●•▪") for line in passage.split("\n") for s in _SENTENCE.split(line) if s.strip(" ●•▪")]
    best = max(lines, key=lambda s: len(_words(s) & wanted), default="")
    return best if len(best) <= MAX_QUOTE else best[:MAX_QUOTE].rsplit(" ", 1)[0]


def check_markers(text: str, sources: dict[str, dict]) -> tuple[str, dict[str, dict]]:
    """(text with only the fitting markers, cited sources). sources: id -> {title, text, url?}. A marker is dropped when
    its source doesn't exist, shares under two content words with the marked sentence, or is a peer it doesn't name."""
    text = _LOOSE.sub(lambda m: "".join(f" [{i}]" for i in re.findall(r"[FNPX]\d+", m[1])),
                      _BOLD.sub(r"\1", text or ""))
    text = _AFTER_STOP.sub(lambda m: " " + re.sub(r"\s+", " ", m[2]).strip() + m[1], text)
    claimed: dict[str, set] = {}
    lines = []
    for line in text.split("\n"):
        out = []
        for sentence in _SENTENCE.split(line):
            said = _words(strip_markers(sentence))

            def keep(m):
                sid = m[0].strip()[1:-1]
                src = sources.get(sid)
                if not src:
                    return ""
                if sid[0] == "P":  # a peer's figure: the sentence must name that peer (names can be short: AMD)
                    fits = bool(set(_tokens(sentence)) & set(_tokens(src["title"])) - _STOP - {"inc", "corp", "group", "the"})
                else:
                    fits = len(said & _words(f"{src['title']} {src['text']}")) >= 2
                if not fits:
                    return ""
                claimed.setdefault(sid, set()).update(said)
                return " " + m[0].strip()
            out.append(MARK.sub(keep, sentence))
        lines.append(" ".join(out))
    cited = {sid: {"id": sid, "title": sources[sid]["title"], "quote": _quote(sources[sid]["text"], said),
                   "url": sources[sid].get("url")} for sid, said in claimed.items()}
    return "\n".join(lines), cited


def _labels(match: str) -> list[str]:
    """'Net Income / Revenue (FY2025)' -> ['Net Income', 'Revenue']; longest names first, so 'Cash' isn't found
    inside 'Operating Cash Flow'."""
    found = []
    for name in sorted(ALIASES, key=len, reverse=True):
        if name in match:
            found.append(name)
            match = match.replace(name, "")
    return found


def cite_figures(text: str, metrics: dict, dollars_only: bool = False) -> tuple[str, dict[str, dict]]:
    """Adds [X#] after each figure that equals an SEC metric (or a ratio/growth of them) named in its sentence."""
    matches: list[tuple[int, str]] = []
    check_figures(text, metrics, [], matches)
    values = _series(metrics)
    ids = {name: f"X{i}" for i, name in enumerate(metrics or {}, 1)}
    cited, out, last, seen, sentence_end = {}, [], 0, set(), -1
    for end, match in sorted(matches):
        if dollars_only and any(op in match for op in (" / ", " above ", " growth ")):
            continue
        if end > sentence_end:  # one marker per metric per sentence is enough
            seen = set()
            stop = re.search(r"\n|[.!?](?=\s)", text[end:])
            sentence_end = end + stop.start() if stop else len(text)
        new = [n for n in _labels(match) if n in ids and n not in seen]
        if not new:
            continue
        seen.update(new)
        at = end + len(re.match(r"[)*]*", text[end:])[0])  # after a closing ")" or "**"
        out += [text[last:at], *(f" [{ids[n]}]" for n in new)]
        last = at
        for n in new:
            by_year = " · ".join(f"FY{y} {_money(v)}" for y, v in values[n].items() if y != "latest")
            cited[ids[n]] = {"id": ids[n], "title": n, "url": None,
                             "quote": f"{by_year or metrics[n].get('value')}. {metrics[n].get('source') or ''}".strip()}
    return "".join(out) + text[last:], cited
