"""Agent A — Code generator / fixer.

Receives the user prompt (or error feedback on retries) and produces a
complete set of Node.js/Express project files.
"""

from __future__ import annotations

import re
from pathlib import Path

from langchain_core.messages import HumanMessage, SystemMessage
from langchain_ollama import ChatOllama

from src.config import AppConfig
from src.state import AgentState
from src.tools.file_ops import write_files

_PROMPTS_DIR = Path(__file__).resolve().parent.parent / "prompts"


def _load_system_prompt() -> str:
    return (_PROMPTS_DIR / "coder_system.md").read_text(encoding="utf-8")


def _parse_file_blocks(text: str) -> dict[str, str]:
    """Extract ``<file path="...">…</file>`` blocks from the LLM response."""
    pattern = re.compile(
        r'<file\s+path="([^"]+)">\s*\n?(.*?)\s*</file>',
        re.DOTALL,
    )
    files: dict[str, str] = {}
    for match in pattern.finditer(text):
        file_path = match.group(1).strip()
        content = match.group(2)
        files[file_path] = content
    return files


def _build_user_message(state: AgentState) -> str:
    """Compose the human message for the LLM depending on whether this is the
    first attempt or a retry with error feedback."""
    parts: list[str] = []

    if state.get("error_feedback"):
        parts.append("The previous attempt had errors. Here is the feedback:\n")
        parts.append(state["error_feedback"])
        parts.append("\n\nPlease fix all the issues and return the COMPLETE corrected project files.")

        if state.get("project_files"):
            parts.append("\n\nHere are the current project files for reference:\n")
            for fp, content in state["project_files"].items():
                parts.append(f'<file path="{fp}">\n{content}\n</file>\n')
    else:
        parts.append(f"User request: {state['user_prompt']}")

    return "\n".join(parts)


def create_coder_node(config: AppConfig):
    """Return a LangGraph node function for the coder agent."""

    llm = ChatOllama(
        model=config.ollama.model,
        base_url=config.ollama.base_url,
        temperature=0.2,
    )
    system_prompt = _load_system_prompt()
    workspace = config.workspace.resolved_path

    def coder_node(state: AgentState) -> dict:
        print(f"\n{'='*60}")
        print(f"  AGENT A (Coder) — iteration {state.get('iteration', 0)}")
        print(f"{'='*60}")

        user_msg = _build_user_message(state)
        messages = [
            SystemMessage(content=system_prompt),
            HumanMessage(content=user_msg),
        ]

        response = llm.invoke(messages)
        raw_text: str = response.content

        project_files = _parse_file_blocks(raw_text)

        if not project_files:
            print("  [warn] LLM did not return any <file> blocks — "
                  "attempting fallback parse")
            project_files = _fallback_parse(raw_text)

        project_files = {
            fp: content
            for fp, content in project_files.items()
            if not _is_test_file(fp)
        }

        if project_files:
            written = write_files(workspace, project_files)
            print(f"  Wrote {len(written)} file(s) to workspace")
            for w in written:
                print(f"    - {w}")
        else:
            print("  [error] Could not extract any files from LLM output")

        return {
            "project_files": project_files,
            "phase": "coding",
            "error_feedback": "",
        }

    return coder_node


def _is_test_file(path: str) -> bool:
    """Return True if *path* looks like a test file."""
    lower = path.lower()
    return (
        "test" in lower
        or "__tests__" in lower
        or lower.endswith(".test.js")
        or lower.endswith(".spec.js")
    )


def _fallback_parse(text: str) -> dict[str, str]:
    """Best-effort extraction when the LLM wraps code in markdown fences
    instead of ``<file>`` tags."""
    files: dict[str, str] = {}
    fence_pattern = re.compile(
        r"```(?:json|javascript|js)?\s*\n(.*?)```",
        re.DOTALL,
    )
    blocks = fence_pattern.findall(text)

    for i, block in enumerate(blocks):
        block = block.strip()
        if not block:
            continue
        if block.lstrip().startswith("{") and '"name"' in block:
            files["package.json"] = block
        elif "express" in block.lower() or "require(" in block:
            files["app.js"] = block
        else:
            files[f"file_{i}.js"] = block
    return files
