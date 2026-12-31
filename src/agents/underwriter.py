# src/agents/underwriter.py
from src.agents.state import AgentState
from config.logger import setup_logger
from config.llm import chat
from src.agents.risk_analyst import prompt_metrics
from src.agents.grounding import key_ratios

logger = setup_logger(__name__)

def underwriter_node(state: AgentState) -> dict:
    """
    Node 4: Underwriter Agent
    Synthesizes the financial metrics, risk analysis, and macro analysis into a final Credit Memo.
    """
    ticker = state.get("ticker")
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
    Your analysts have provided you with reports on {ticker}. You need to synthesize these into a final Credit Underwriting Memo.
    CRITICAL GROUNDING RULES:
    1. Base every finding STRICTLY on the facts, metrics, and segments explicitly stated in the provided SEC Context.
    2. DO NOT extrapolate, assume, or bring in external knowledge about the company's other products or divisions (e.g., gaming, personal computing) unless directly mentioned in the excerpt.
    3. If an aspect is not documented in the context, explicitly state that it is not covered.
    4. Total Liabilities is NOT debt. Say "debt" only for Total Debt, and call liabilities "liabilities".
    5. Judge liquidity, cash generation and debt service only from Cash, Total Debt, Interest Expense, Operating Cash Flow
       and Free Cash Flow. If one is N/A, say it is not available. Never compare with a sector, peer or bank standard
       that the inputs don't give.
    6. The Macro & Sector Analysis carries source markers such as [F3] or [N2]. Keep each marker right after the
       statement you take from it. Never invent a marker, and put none on financial figures (they are added later).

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
    # Credit Underwriting Memo: {ticker}
    ## Executive Summary
    ## Quantitative Financial Health
    ## Macroeconomic & Sector Headwinds
    ## Final Underwriting Recommendation (Approve, Review, or Decline with justification)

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
    if revising:
        messages += [
            {"role": "assistant", "content": draft},
            {"role": "user", "content": "A reviewer checked your memo against the inputs and found these problems:\n"
             + "\n".join(f"- {i}" for i in issues)
             + "\nReturn the full corrected memo in the same format. Fix each listed figure using the value given "
               "for it (or remove it where told to); keep every other sentence exactly as it is."},
        ]

    try:
        logger.info(f"[Underwriter Agent] {'Revising' if revising else 'Drafting'} the Credit Memo via Groq...")
        # Temperature is low for a factual, authoritative tone
        response = chat(messages=messages, temperature=0.2)
        final_memo = response.choices[0].message.content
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
