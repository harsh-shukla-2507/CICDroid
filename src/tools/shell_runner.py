"""Safe subprocess wrapper with configurable timeout."""

from __future__ import annotations

import subprocess
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class RunResult:
    """Captures the outcome of a shell command."""

    exit_code: int
    stdout: str
    stderr: str

    @property
    def ok(self) -> bool:
        return self.exit_code == 0

    @property
    def output(self) -> str:
        """Combined stdout + stderr for convenient error reporting."""
        parts: list[str] = []
        if self.stdout.strip():
            parts.append(self.stdout.strip())
        if self.stderr.strip():
            parts.append(self.stderr.strip())
        return "\n".join(parts)


def run_command(
    cmd: list[str],
    *,
    cwd: str | Path | None = None,
    timeout: int = 120,
    env: dict[str, str] | None = None,
) -> RunResult:
    """Execute *cmd* in a subprocess and return a ``RunResult``.

    Parameters
    ----------
    cmd:
        Command and arguments as a list (no shell=True for safety).
    cwd:
        Working directory for the child process.
    timeout:
        Maximum wall-clock seconds before the process is killed.
    env:
        Optional extra environment variables merged with the current env.
    """
    import os

    full_env = {**os.environ, **(env or {})}

    try:
        proc = subprocess.run(
            cmd,
            cwd=str(cwd) if cwd else None,
            capture_output=True,
            text=True,
            timeout=timeout,
            env=full_env,
        )
        return RunResult(
            exit_code=proc.returncode,
            stdout=proc.stdout,
            stderr=proc.stderr,
        )
    except subprocess.TimeoutExpired:
        return RunResult(
            exit_code=-1,
            stdout="",
            stderr=f"Command timed out after {timeout}s: {' '.join(cmd)}",
        )
    except FileNotFoundError:
        return RunResult(
            exit_code=-2,
            stdout="",
            stderr=f"Command not found: {cmd[0]}",
        )


def run_shell(
    script: str,
    *,
    cwd: str | Path | None = None,
    timeout: int = 120,
    env: dict[str, str] | None = None,
) -> RunResult:
    """Execute a shell script string via ``/bin/sh``.

    Prefer ``run_command`` with an explicit argument list whenever possible.
    This helper exists for cases like chained npm commands where a shell is
    more practical.
    """
    import os

    full_env = {**os.environ, **(env or {})}

    try:
        proc = subprocess.run(
            script,
            shell=True,
            cwd=str(cwd) if cwd else None,
            capture_output=True,
            text=True,
            timeout=timeout,
            env=full_env,
        )
        return RunResult(
            exit_code=proc.returncode,
            stdout=proc.stdout,
            stderr=proc.stderr,
        )
    except subprocess.TimeoutExpired:
        return RunResult(
            exit_code=-1,
            stdout="",
            stderr=f"Shell script timed out after {timeout}s",
        )
