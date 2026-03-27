"""LangGraph workflow — wires the three agents into a cyclic state machine."""

from __future__ import annotations

from langgraph.graph import END, StateGraph

from src.agents.coder import create_coder_node
from src.agents.deployer import create_deployer_node
from src.agents.tester import create_tester_node
from src.config import AppConfig
from src.state import AgentState


def _route_after_test(state: AgentState) -> str:
    """Decide where to go after the tester finishes."""
    if state.get("test_passed"):
        return "pass"
    if state.get("iteration", 0) >= state.get("max_iterations", 5):
        return "max_retries"
    return "fail"


def _route_after_deploy(state: AgentState) -> str:
    """Decide where to go after the deployer finishes."""
    if state.get("deploy_success"):
        return "success"
    if state.get("iteration", 0) >= state.get("max_iterations", 5):
        return "max_retries"
    return "fail"


def build_graph(config: AppConfig) -> StateGraph:
    """Construct and compile the multi-agent workflow graph.

    Flow::

        coder  ──►  tester  ──► deployer ──► END
          ▲            │            │
          └── (fail) ──┘            │
          └──────── (fail) ─────────┘
    """
    coder_node = create_coder_node(config)
    tester_node = create_tester_node(config)
    deployer_node = create_deployer_node(config)

    graph = StateGraph(AgentState)

    graph.add_node("coder", coder_node)
    graph.add_node("tester", tester_node)
    graph.add_node("deployer", deployer_node)

    graph.set_entry_point("coder")
    graph.add_edge("coder", "tester")

    graph.add_conditional_edges(
        "tester",
        _route_after_test,
        {
            "pass": "deployer",
            "fail": "coder",
            "max_retries": END,
        },
    )

    graph.add_conditional_edges(
        "deployer",
        _route_after_deploy,
        {
            "success": END,
            "fail": "coder",
            "max_retries": END,
        },
    )

    return graph.compile()
