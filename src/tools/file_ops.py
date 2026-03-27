"""Workspace file management utilities."""

from __future__ import annotations

import shutil
from pathlib import Path


def write_files(workspace: Path, files: dict[str, str]) -> list[str]:
    """Write *files* (relative-path -> content) into *workspace*.

    Returns the list of absolute paths that were written.
    """
    written: list[str] = []
    for rel_path, content in files.items():
        target = workspace / rel_path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")
        written.append(str(target))
    return written


def read_files(workspace: Path, globs: list[str] | None = None) -> dict[str, str]:
    """Read files from *workspace* matching any of the *globs*.

    If *globs* is ``None`` a sensible default set is used that covers
    typical Node.js project files.
    """
    if globs is None:
        globs = ["**/*.js", "**/*.json", "**/*.ts", "**/*.mjs"]

    result: dict[str, str] = {}
    for pattern in globs:
        for p in sorted(workspace.glob(pattern)):
            if p.is_file() and "node_modules" not in p.parts:
                rel = str(p.relative_to(workspace))
                try:
                    result[rel] = p.read_text(encoding="utf-8")
                except UnicodeDecodeError:
                    continue
    return result


def clean_workspace(workspace: Path) -> None:
    """Remove everything inside *workspace* except ``.gitkeep``."""
    if not workspace.exists():
        workspace.mkdir(parents=True, exist_ok=True)
        return

    for child in workspace.iterdir():
        if child.name == ".gitkeep":
            continue
        if child.is_dir():
            shutil.rmtree(child)
        else:
            child.unlink()
