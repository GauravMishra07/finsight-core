# src/agents/graph.py
from langgraph.graph import StateGraph, START, END
from src.agents.state import AgentState
from src.agents.extractor import extractor_node
from src.agents.risk_analyst import risk_analyst_node
from src.agents.macro_reviewer import macro_reviewer_node, news_node, filing_search
from src.agents.underwriter import underwriter_node
from src.agents.critic import critic_node, route_after_critic
from config.logger import setup_logger
from config import telemetry

logger = setup_logger(__name__)


def _timed(name, fn):
    """Per-agent latency; also tags LLM calls made inside with the node name."""
    def node(state):
        label = name
        if name == "underwriter" and (state.get("verification") or {}).get("issues"):
            label = "revision"  # the critic sent the memo back: its own row on the progress screen and in Run details
        telemetry.current_node.set(label)  # each node runs in its own copied context, so this doesn't leak
        with telemetry.span(label, node=True):
            return fn(state)
    return node

def _extract_and_search(state):
    """Ingest, then fetch the macro reviewer's filing context in the same node (see the superstep note below)."""
    out = extractor_node(state)
    if out.get("filing_chunks_indexed"):
        out["filing_context"] = filing_search(out["tenant_id"])
    return out


def build_finsight_graph():
    """
    Constructs and compiles the FinSight multi-agent workflow graph.
    
    Flow:
    [Start] -> (Extractor + filing search || News) -> (Risk Analyst || Macro Reviewer) -> Underwriter -> Critic
    Critic -> Underwriter (revise, bounded) | [END]
    """
    logger.info("Initializing FinSight multi-agent StateGraph...")

    # 1. Initialize StateGraph with our custom AgentState schema
    workflow = StateGraph(AgentState)

    # 2. Register Nodes (Agents)
    for name, fn in [("extractor", _extract_and_search), ("news", news_node), ("risk_analyst", risk_analyst_node),
                     ("macro_reviewer", macro_reviewer_node), ("underwriter", underwriter_node),
                     ("critic", critic_node)]:
        workflow.add_node(name, _timed(name, fn))

    # 3. Define Edges
    # LangGraph runs in supersteps: a node starts only after every node of the previous step has finished.
    # So keep the graph three clean steps; an extra node on one branch (or two plain edges into the
    # underwriter from different steps) makes branches wait on each other or runs a node twice.
    # Step 1: news needs only the ticker, so it overlaps the (cold: ~30 s) ingest
    workflow.add_edge(START, "extractor")
    workflow.add_edge(START, "news")
    # Step 2: risk and macro write disjoint keys, so they run in parallel
    workflow.add_edge("extractor", "risk_analyst")
    workflow.add_edge(["extractor", "news"], "macro_reviewer")
    # Step 3: one underwriter run, after both
    workflow.add_edge(["risk_analyst", "macro_reviewer"], "underwriter")
    # Step 4+: the critic checks the memo's figures and verdict; problems send it back to the underwriter
    # (at most critic.MAX_REVISIONS times), which then revises its own draft instead of starting over.
    workflow.add_edge("underwriter", "critic")
    workflow.add_conditional_edges("critic", route_after_critic, {"revise": "underwriter", "done": END})
    
    logger.info("Graph edges connected. Compiling state network...")
    
    # 4. Compile Graph
    app = workflow.compile()
    
    logger.info("FinSight multi-agent network successfully compiled.")
    return app

# Expose a ready-to-run compiled graph instance
finsight_graph = build_finsight_graph()