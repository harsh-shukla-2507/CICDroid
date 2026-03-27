"""Shared state definition that flows through the LangGraph workflow."""

from __future__ import annotations

from typing import Annotated, TypedDict

from langgraph.graph import add_messages


class AgentState(TypedDict):
    """State shared across all agents in the graph.

    Attributes
    ----------
    user_prompt:      The original natural-language request from the user.
    project_files:    Mapping of relative file path -> file content for the
                      generated Node.js project.
    test_files:       Mapping of relative file path -> file content for the
                      generated Jest test files.
    test_results:     Combined stdout / stderr captured from ``npm test``.
    test_passed:      Whether the most recent test run succeeded.
    deploy_log:       Combined stdout / stderr captured from the deploy step.
    deploy_success:   Whether the most recent deploy + health-check succeeded.
    error_feedback:   Human-readable error context forwarded back to the coder
                      agent on a retry iteration.
    iteration:        Current retry count (starts at 0).
    max_iterations:   Safety cap to prevent infinite loops.
    messages:         LangGraph message list (uses ``add_messages`` reducer so
                      new messages are appended automatically).
    phase:            Current workflow phase for logging / display purposes.
    """

    user_prompt: str
    project_files: dict[str, str]
    test_files: dict[str, str]
    test_results: str
    test_passed: bool
    deploy_log: str
    deploy_success: bool
    error_feedback: str
    iteration: int
    max_iterations: int
    messages: Annotated[list, add_messages]
    phase: str
