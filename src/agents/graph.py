# src/agents/graph.py
from langgraph.graph import StateGraph, START, END
from src.agents.state import AgentState
from src.agents.extractor import extractor_node
from src.agents.risk_analyst import risk_analyst_node
from src.agents.macro_reviewer import macro_reviewer_node, news_node, filing_search_node
from src.agents.underwriter import underwriter_node
from config.logger import setup_logger
from config import telemetry

logger = setup_logger(__name__)


def _timed(name, fn):
    """Per-agent latency; also tags LLM calls made inside with the node name."""
    def node(state):
        telemetry.current_node.set(name)  # each node runs in its own copied context, so this doesn't leak
        with telemetry.span(name, node=True):
            return fn(state)
    return node

def build_finsight_graph():
    """
    Constructs and compiles the FinSight multi-agent workflow graph.
    
    Flow:
    [Start] -> (Extractor || News)
    Extractor -> (Risk Analyst || Filing Search); (Filing Search + News) -> Macro Reviewer
    (Risk Analyst + Macro Reviewer) -> Underwriter -> [END]
    """
    logger.info("Initializing FinSight multi-agent StateGraph...")
    
    # 1. Initialize StateGraph with our custom AgentState schema
    workflow = StateGraph(AgentState)
    
    # 2. Register Nodes (Agents)
    for name, fn in [("extractor", extractor_node), ("risk_analyst", risk_analyst_node),
                     ("macro_reviewer", macro_reviewer_node), ("underwriter", underwriter_node),
                     ("news", news_node), ("filing_search", filing_search_node)]:
        workflow.add_node(name, _timed(name, fn))
    
    # 3. Define Entry Point
    workflow.set_entry_point("extractor")
    
    # 4. Define Edges
    # Risk and macro read only ticker/tenant_id and write disjoint keys, so they run in parallel;
    # underwriter waits for both
    workflow.add_edge("extractor", "risk_analyst")
    # News needs only the ticker, so it overlaps the (cold: ~30 s) ingest; macro waits for both inputs
    workflow.add_edge(START, "news")
    workflow.add_edge("extractor", "filing_search")
    workflow.add_edge(["filing_search", "news"], "macro_reviewer")
    workflow.add_edge("risk_analyst", "underwriter")
    workflow.add_edge("macro_reviewer", "underwriter")
    workflow.add_edge("underwriter", END)
    
    logger.info("Graph edges connected. Compiling state network...")
    
    # 5. Compile Graph
    app = workflow.compile()
    
    logger.info("FinSight multi-agent network successfully compiled.")
    return app

# Expose a ready-to-run compiled graph instance
finsight_graph = build_finsight_graph()