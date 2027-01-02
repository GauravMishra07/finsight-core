# src/agents/underwriter.py
import json
import re

from src.agents.state import AgentState
from config.logger import setup_logger
from config.llm import chat
from src.agents.risk_analyst import prompt_metrics
from src.agents.grounding import headings_present, key_ratios, verdict_from_memo

logger = setup_logger(__name__)

# Characters models swap when they copy text, one for one so that positions stay the same
_SAME = str.maketrans({**dict.fromkeys("\u2010\u2011\u2012\u2013\u2014\u2015\u2212", "-"),
                       **dict.fromkeys("\u00a0\u2007\u2009\u202f", " "), "\u2018": "'", "\u2019": "'", "\u201c": '"', "\u201d": '"'})


def apply_edits(draft: str, raw: str) -> str:
    """The draft with the model's edits, {"edits": [{"find", "replace"}]}. An edit whose text isn't in the draft exactly
    once is skipped: guessing between two places could break a right sentence. Raises on invalid JSON."""
    data = json.loads(raw)
    edits = data.get("edits") if isinstance(data, dict) else None
    applied = 0
    for e in edits if isinstance(edits, list) else []:
        find, replace = (e.get("find"), e.get("replace")) if isinstance(e, dict) else (None, None)
        if not isinstance(find, str) or not isinstance(replace, str) or not find.strip():
            continue
        flat, find = draft.translate(_SAME), find.strip().translate(_SAME)
        # Not inside a longer word or number: "1.2%" must not change "11.2%"
        places = [m.start() for m in re.finditer(rf"(?<![\w.,])(?={re.escape(find)}(?!\w))" if find[0].isalnum()
                                                 else rf"(?={re.escape(find)}(?!\w))", flat)]
        if flat.count(find) != 1 or not places:
            continue
        draft = draft[:places[0]] + replace.strip() + draft[places[0] + len(find):]
        applied += 1
    logger.info(f"[Underwriter Agent] Applied {applied} of {len(edits) if isinstance(edits, list) else 0} edits.")
    return draft


def underwriter_node(state: AgentState) -> dict:
    """
    Node 4: Underwriter Agent
    Synthesizes the financial metrics, risk analysis, and macro analysis into a final Credit Memo.
    """
    ticker = state.get("ticker")
    name = state.get("company_name") or ticker
    title = f"# Credit Underwriting Memo: {name}" + (f" ({ticker})" if name != ticker else "")
    errors = state.get("errors", [])
    
    logger.info(f"[Underwriter Agent] Initiating final synthesis for {ticker}...")
    
    # 1. Validation: Ensure downstream data exists
    if errors:
        logger.warning(f"[Underwriter Agent] Upstream errors detected: {errors}")
        # We can choose to proceed with warnings or halt. We'll proceed but note it.

    metrics = state.get("financial_metrics", {})
    risk_analysis = state.get("risk_analysis", "Not available.")
    macro_analysis = state.get("macro_analysis", "Not available.")
    
    if not metrics and risk_analysis == "Not available." and macro_analysis == "Not available.":
        error_msg = f"Underwriter Failed: Insufficient data to synthesize memo for {ticker}."
        logger.error(error_msg)
        return {"errors": [error_msg]}

    # 2. Construct the Synthesis Prompt
    prompt = f"""
    You are the Lead Credit Officer for an enterprise commercial bank.
    Your analysts have provided you with reports on {name} (ticker: {ticker}). You need to synthesize these into a final Credit Underwriting Memo.
    CRITICAL GROUNDING RULES:
    1. Base every finding STRICTLY on the facts, metrics, and segments explicitly stated in the provided SEC Context.
    2. DO NOT extrapolate, assume, or bring in external knowledge about the company's other products or divisions (e.g., gaming, personal computing) unless directly mentioned in the excerpt.
    3. If an aspect is not documented in the context, explicitly state that it is not covered.
    4. Total Liabilities is NOT debt. Say "debt" only for Total Debt, and call liabilities "liabilities".
    5. Judge liquidity, refinancing, cash generation and debt service only from the cash, debt, interest and cash flow
       figures below, e.g. cash and short-term investments against the debt due in 12 months. If one is N/A, say it is
       not available. Never compare with a typical, sector, peer or bank standard that the inputs don't give.
    6. The Macro & Sector Analysis carries source markers such as [F3] or [N2]. Keep each marker right after the
       statement you take from it. Never invent a marker, and put none on financial figures (they are added later).
    7. Write no table and no list of metrics. A table of every metric, its latest value and its change is added under
       "Quantitative Financial Health" for you. Don't repeat it: quote a figure only where your argument needs it.

    Inputs from your team:
    ---
    1. Financial Metrics:
    {prompt_metrics(metrics)}

    1b. Key ratios, computed exactly from the metrics above. Quote these; never compute your own ratios,
    margins or growth rates, and name the fiscal year of every figure you give:
    {key_ratios(metrics)}

    2. Internal Risk Analysis:
    {risk_analysis}

    3. Macro & Sector Analysis:
    {macro_analysis}
    ---

    Task: Write a highly professional, definitive Credit Underwriting Memo.
    Format your response strictly in Markdown using the following structure:
    {title}
    ## Executive Summary
    ## Quantitative Financial Health
    (three short paragraphs: profitability and its trend; leverage and debt service; liquidity and refinancing)
    ## Macroeconomic & Sector Headwinds
    ## Final Underwriting Recommendation (Approve, Review, or Decline with justification)
    (open with exactly one of the three words; if approval depends on further checks, that is Review)

    Maintain a serious, objective, and analytical tone.
    """

    messages = [
        {"role": "system", "content": "You are a Lead Credit Officer writing Markdown memos."},
        {"role": "user", "content": prompt},
    ]
    # Second pass: the critic found problems, so revise the draft instead of writing a new one.
    verification = state.get("verification") or {}
    draft, issues = state.get("final_memo"), verification.get("issues")
    revising = bool(draft and issues)
    # A missing heading or verdict needs the whole memo again; anything else only the lines that change
    full = revising and (headings_present(draft) < 1 or verdict_from_memo(draft) is None)
    if revising:
        messages += [
            {"role": "assistant", "content": draft},
            {"role": "user", "content": "A reviewer checked your memo against the inputs and found these problems:\n"
             + "\n".join(f"- {i}" for i in issues)
             + "\nFix each listed problem using the value given for it (or remove it where told to). "
             + ("Return the full corrected memo in the same format; keep every other sentence exactly as it is." if full else
                'Return only the changes, as JSON: {"edits": [{"find": "...", "replace": "..."}]}. "find" is the whole '
                'sentence or line to change, copied character for character from your memo so that it occurs there only '
                'once; "replace" is its corrected version in the same Markdown, or "" to delete it.')},
        ]

    try:
        logger.info(f"[Underwriter Agent] {'Revising' if revising else 'Drafting'} the Credit Memo via Groq...")
        # Temperature is low for a factual, authoritative tone
        as_json = {"response_format": {"type": "json_object"}} if revising and not full else {}
        response = chat(messages=messages, temperature=0.2, **as_json)
        final_memo = response.choices[0].message.content
        if as_json:
            final_memo = apply_edits(draft, final_memo)
        else:  # LCID's memo was titled "LCIN"
            final_memo = re.sub(r"\A\s*# [^\n]*", lambda _: title, final_memo or "")
        logger.info(f"[Underwriter Agent] Successfully generated Credit Memo for {ticker}.")
        if revising:
            return {"final_memo": final_memo or draft,
                    "verification": {**verification, "revisions": verification.get("revisions", 0) + 1}}
        return {"final_memo": final_memo}

    except Exception as e:
        if revising:  # keep the first draft; a failed revision shouldn't fail (or un-cache) the report
            logger.warning(f"[Underwriter Agent] Revision failed, keeping the draft: {e}")
            return {"verification": {**verification, "revisions": verification.get("revisions", 0) + 1}}
        error_msg = f"Underwriter Failed during Groq inference: {str(e)}"
        logger.error(error_msg)
        return {"errors": [error_msg]}
