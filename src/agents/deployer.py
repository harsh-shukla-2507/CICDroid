"""Agent C — Local deployer.

Starts the generated Node.js application as a local process, performs a
health check, and reports success or failure.
"""

from __future__ import annotations

import signal
import subprocess
import time
from pathlib import Path

import requests

from src.config import AppConfig
from src.state import AgentState


def _health_check(port: int, retries: int = 5, delay: float = 2.0) -> tuple[bool, str]:
    """Try to reach ``http://localhost:<port>/`` and expect HTTP 200."""
    url = f"http://localhost:{port}/"
    last_status: int | None = None
    for attempt in range(1, retries + 1):
        try:
            resp = requests.get(url, timeout=5)
            last_status = resp.status_code
            if resp.status_code == 200:
                return True, f"Health check OK — HTTP {resp.status_code}"
        except requests.ConnectionError:
            pass
        except requests.Timeout:
            pass
        if attempt < retries:
            time.sleep(delay)

    if last_status is not None:
        return (
            False,
            f"Health check failed — GET / returned HTTP {last_status} "
            f"(expected 200) after {retries} attempts",
        )
    return False, f"Health check failed — could not connect to {url} after {retries} attempts"


def _kill_process(proc: subprocess.Popen) -> None:
    """Gracefully terminate the child process tree."""
    try:
        proc.send_signal(signal.SIGTERM)
        proc.wait(timeout=5)
    except (subprocess.TimeoutExpired, OSError):
        proc.kill()
        proc.wait(timeout=3)


def create_deployer_node(config: AppConfig):
    """Return a LangGraph node function for the deployer agent."""

    workspace = config.workspace.resolved_path
    port = config.workflow.deploy_port
    timeout = config.workflow.deploy_timeout_seconds

    def deployer_node(state: AgentState) -> dict:
        print(f"\n{'='*60}")
        print(f"  AGENT C (Deployer) — iteration {state.get('iteration', 0)}")
        print(f"{'='*60}")

        import os

        env = {**os.environ, "PORT": str(port)}

        npm_install = subprocess.run(
            ["npm", "install"],
            cwd=str(workspace),
            capture_output=True,
            text=True,
            timeout=timeout,
            env=env,
        )

        if npm_install.returncode != 0:
            log = npm_install.stdout + "\n" + npm_install.stderr
            print(f"  npm install FAILED:\n{log[-1000:]}")
            return {
                "deploy_log": log,
                "deploy_success": False,
                "error_feedback": (
                    "DEPLOY FAILURE — npm install failed.\n\n"
                    f"Output:\n{log}\n\n"
                    "Fix the package.json or dependency issues and return "
                    "the complete corrected project files."
                ),
                "phase": "deploying",
                "iteration": state.get("iteration", 0) + 1,
            }

        print(f"  Starting app on port {port} ...")
        proc = subprocess.Popen(
            ["npm", "start"],
            cwd=str(workspace),
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            env=env,
        )

        time.sleep(3)

        if proc.poll() is not None:
            stdout = proc.stdout.read() if proc.stdout else ""
            log = f"Process exited immediately with code {proc.returncode}\n{stdout}"
            print(f"  App crashed on start:\n{log[-1000:]}")
            return {
                "deploy_log": log,
                "deploy_success": False,
                "error_feedback": (
                    "DEPLOY FAILURE — the app crashed immediately.\n\n"
                    f"Output:\n{log}\n\n"
                    "Fix the code so the app starts and listens on the "
                    "configured port. Return the complete corrected project files."
                ),
                "phase": "deploying",
                "iteration": state.get("iteration", 0) + 1,
            }

        ok, msg = _health_check(port)
        print(f"  {msg}")

        _kill_process(proc)
        remaining_stdout = proc.stdout.read() if proc.stdout else ""
        full_log = remaining_stdout

        if ok:
            print(f"  Deployment SUCCEEDED on http://localhost:{port}")
            return {
                "deploy_log": full_log,
                "deploy_success": True,
                "error_feedback": "",
                "phase": "done",
            }

        print("  Deployment FAILED — health check did not pass")
        return {
            "deploy_log": full_log,
            "deploy_success": False,
            "error_feedback": (
                f"DEPLOY FAILURE — {msg}\n\n"
                f"Server log:\n{full_log}\n\n"
                "The app started but did not respond to HTTP requests on "
                f"port {port}. Fix the code and return the complete "
                "corrected project files."
            ),
            "phase": "deploying",
            "iteration": state.get("iteration", 0) + 1,
        }

    return deployer_node
