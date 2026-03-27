"""Tests for the tools modules (shell_runner, file_ops)."""

from __future__ import annotations

import tempfile
from pathlib import Path

from src.tools.file_ops import clean_workspace, read_files, write_files
from src.tools.shell_runner import run_command, run_shell


class TestShellRunner:
    def test_run_command_echo(self):
        result = run_command(["echo", "hello"])
        assert result.ok
        assert "hello" in result.stdout

    def test_run_command_failure(self):
        result = run_command(["false"])
        assert not result.ok

    def test_run_command_timeout(self):
        result = run_command(["sleep", "10"], timeout=1)
        assert not result.ok
        assert "timed out" in result.stderr

    def test_run_command_not_found(self):
        result = run_command(["nonexistent_command_xyz"])
        assert not result.ok
        assert "not found" in result.stderr.lower()

    def test_run_shell_echo(self):
        result = run_shell("echo hello && echo world")
        assert result.ok
        assert "hello" in result.stdout
        assert "world" in result.stdout


class TestFileOps:
    def test_write_and_read(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            ws = Path(tmpdir)
            files = {
                "app.js": "console.log('hi');",
                "package.json": '{"name":"test"}',
            }
            written = write_files(ws, files)
            assert len(written) == 2

            read_back = read_files(ws)
            assert "app.js" in read_back
            assert "package.json" in read_back
            assert read_back["app.js"] == "console.log('hi');"

    def test_write_nested(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            ws = Path(tmpdir)
            files = {"src/routes/index.js": "module.exports = {};"}
            write_files(ws, files)
            assert (ws / "src" / "routes" / "index.js").exists()

    def test_clean_workspace(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            ws = Path(tmpdir)
            (ws / "app.js").write_text("x")
            (ws / ".gitkeep").write_text("")
            sub = ws / "subdir"
            sub.mkdir()
            (sub / "file.txt").write_text("y")

            clean_workspace(ws)

            remaining = list(ws.iterdir())
            assert len(remaining) == 1
            assert remaining[0].name == ".gitkeep"
