"""CLI entry point for CICDroid.

Usage::

    python -m src.main "Create an Express.js REST API for a todo list"
"""

from __future__ import annotations

import argparse
import sys

from src.config import load_config
from src.graph import build_graph
from src.tools.file_ops import clean_workspace


def main() -> None:
    parser = argparse.ArgumentParser(
        description="CICDroid — Multi-Agent CI/CD Orchestrator",
    )
    parser.add_argument(
        "prompt",
        help="Natural-language description of the Node.js app to build",
    )
    parser.add_argument(
        "--config",
        default=None,
        help="Path to config.yaml (default: auto-detect)",
    )
    parser.add_argument(
        "--clean",
        action="store_true",
        default=True,
        help="Clean the workspace before starting (default: True)",
    )
    parser.add_argument(
        "--no-clean",
        action="store_false",
        dest="clean",
        help="Do not clean the workspace before starting",
    )

    args = parser.parse_args()

    config = load_config(args.config)

    if args.clean:
        print("[*] Cleaning workspace ...")
        clean_workspace(config.workspace.resolved_path)

    app = build_graph(config)

    initial_state = {
        "user_prompt": args.prompt,
        "project_files": {},
        "test_files": {},
        "test_results": "",
        "test_passed": False,
        "deploy_log": "",
        "deploy_success": False,
        "error_feedback": "",
        "iteration": 0,
        "max_iterations": config.workflow.max_iterations,
        "messages": [],
        "phase": "init",
    }

    print(f"[*] Starting CICDroid pipeline")
    print(f"    Model   : {config.ollama.model}")
    print(f"    Retries : {config.workflow.max_iterations}")
    print(f"    Port    : {config.workflow.deploy_port}")
    print(f"    Prompt  : {args.prompt}")
    print()

    final_state = app.invoke(initial_state)

    print(f"\n{'='*60}")
    if final_state.get("deploy_success"):
        port = config.workflow.deploy_port
        print(f"  SUCCESS — app built, tested, and verified on port {port}")
        print(f"  To run again:  cd workspace && npm start")
    elif final_state.get("test_passed"):
        print("  PARTIAL — tests passed but deployment failed after max retries")
    else:
        print("  FAILED — could not produce passing code within "
              f"{config.workflow.max_iterations} iterations")
    print(f"{'='*60}\n")

    sys.exit(0 if final_state.get("deploy_success") else 1)


if __name__ == "__main__":
    main()
