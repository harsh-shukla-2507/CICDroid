"""Agent B — Test writer and runner.

Reads the generated project code, asks the LLM to produce Jest tests,
writes them to the workspace, runs ``npm install && npm test``, and
evaluates the results.

On the first pass tests are generated fresh.  On retries the same tests
are reused so Agent A has a stable target.  If the *exact same* failures
persist for ``_STALE_THRESHOLD`` consecutive iterations the tests are
regenerated with extra context about what went wrong ("stale-failure
recovery").

A pre-flight smoke test runs ``GET /`` before generating tests.  If the
app crashes with a 500-class error the tester immediately reports back
without involving the LLM — giving the coder precise feedback.

A sanitizer removes known anti-patterns from LLM-generated tests before
they are written to disk (e.g. ``toContain('')`` which always passes,
``not.toContain('')`` which always fails, unsafe Location header parsing).
"""

from __future__ import annotations

import re
from pathlib import Path

from langchain_core.messages import HumanMessage, SystemMessage
from langchain_ollama import ChatOllama

from src.config import AppConfig
from src.state import AgentState
from src.tools.file_ops import write_files
from src.tools.shell_runner import run_shell

_PROMPTS_DIR = Path(__file__).resolve().parent.parent / "prompts"
_STALE_THRESHOLD = 2


def _load_system_prompt() -> str:
    return (_PROMPTS_DIR / "tester_system.md").read_text(encoding="utf-8")


def _parse_file_blocks(text: str) -> dict[str, str]:
    pattern = re.compile(
        r'<file\s+path="([^"]+)">\s*\n?(.*?)\s*</file>',
        re.DOTALL,
    )
    files: dict[str, str] = {}
    for match in pattern.finditer(text):
        files[match.group(1).strip()] = match.group(2)
    return files


def _sanitize_test_code(code: str) -> str:
    """Remove or fix known anti-patterns that the LLM commonly generates.

    Patterns fixed:
    - ``expect(...).not.toContain('')`` — always fails (empty string is
      in every string).  Removed entirely.
    - ``expect(...).toContain('')`` — always passes, useless.  Removed.
    - ``headers.location.split(...)`` — crashes when Location is undefined
      (common with supertest redirect following).  Lines using this pattern
      are commented out with a note.
    - ``not.toContain('<li>')`` — fragile assertion that depends on empty
      state rather than checking specific content.  Removed.
    """
    lines = code.split("\n")
    cleaned: list[str] = []
    for line in lines:
        stripped = line.strip()

        if re.search(r"\.toContain\(\s*['\"]['\"]", stripped):
            continue
        if re.search(r"\.not\.toContain\(\s*['\"]['\"]", stripped):
            continue

        if re.search(r"\.not\.toContain\(\s*['\"]<li>['\"]", stripped):
            cleaned.append(line.replace(
                stripped,
                f"// REMOVED (fragile empty-state check): {stripped}",
            ))
            continue

        if "headers.location.split" in stripped:
            cleaned.append(line.replace(stripped, f"// REMOVED (unsafe): {stripped}"))
            continue

        cleaned.append(line)

    return "\n".join(cleaned)


def _sanitize_test_files(files: dict[str, str]) -> dict[str, str]:
    """Apply sanitization to all test file contents."""
    sanitized: dict[str, str] = {}
    for path, content in files.items():
        original_len = len(content.split("\n"))
        clean = _sanitize_test_code(content)
        new_len = len(clean.split("\n"))
        if original_len != new_len or content != clean:
            removed = original_len - new_len
            if removed > 0:
                print(f"  [sanitizer] Removed {removed} broken assertion(s) "
                      f"from {path}")
            else:
                print(f"  [sanitizer] Fixed unsafe patterns in {path}")
        sanitized[path] = clean
    return sanitized


def _build_user_message(state: AgentState, regen_context: str = "") -> str:
    parts = ["Here is the full project source code:\n"]
    for fp, content in state.get("project_files", {}).items():
        parts.append(f'<file path="{fp}">\n{content}\n</file>\n')

    if regen_context:
        parts.append(
            "\nThe previous test suite had issues that could not be fixed by "
            "changing the application code alone. Here is what went wrong:\n"
        )
        parts.append(regen_context)
        parts.append(
            "\nWrite a NEW test suite that correctly tests this application's "
            "ACTUAL behavior. Read the source code above very carefully before "
            "writing any test."
        )
    else:
        parts.append("\nWrite comprehensive Jest + Supertest tests for this project.")

    return "\n".join(parts)


def _truncate(text: str, max_chars: int = 4000) -> str:
    if len(text) <= max_chars:
        return text
    half = max_chars // 2
    return text[:half] + "\n... (truncated) ...\n" + text[-half:]


def _extract_failure_signature(test_output: str) -> str:
    """Extract a stable fingerprint of the failing test names so we can
    detect when the exact same tests keep failing."""
    failing = sorted(re.findall(r"● (.+)", test_output))
    return "\n".join(failing)


def _run_preflight(workspace: str, timeout: int) -> str | None:
    """Install deps and hit GET / to see if the app boots at all.

    Returns ``None`` if the app responds with 2xx, otherwise returns
    a diagnostic string describing the crash.
    """
    install = run_shell(
        "npm install 2>&1",
        cwd=workspace,
        timeout=timeout,
    )
    if not install.ok:
        return f"npm install failed (exit {install.exit_code}):\n{install.output[-2000:]}"

    smoke_js = (
        "const app = require('./app');\n"
        "const http = require('http');\n"
        "const server = app.listen(0, () => {\n"
        "  const port = server.address().port;\n"
        "  http.get('http://127.0.0.1:' + port + '/', (res) => {\n"
        "    let body = '';\n"
        "    res.on('data', c => body += c);\n"
        "    res.on('end', () => {\n"
        "      console.log('STATUS:' + res.statusCode);\n"
        "      if (res.statusCode >= 500) console.log('BODY:' + body);\n"
        "      server.close(() => process.exit(res.statusCode >= 500 ? 1 : 0));\n"
        "    });\n"
        "  }).on('error', (e) => {\n"
        "    console.log('ERR:' + e.message);\n"
        "    server.close(() => process.exit(1));\n"
        "  });\n"
        "});\n"
    )
    smoke_result = run_shell(
        f"node -e {_shell_quote(smoke_js)}",
        cwd=workspace,
        timeout=15,
    )
    if smoke_result.ok:
        return None

    return (
        f"Pre-flight check: GET / returned a server error.\n"
        f"Output:\n{smoke_result.output[-2000:]}"
    )


def _shell_quote(s: str) -> str:
    """Single-quote a string for the shell, escaping embedded single quotes."""
    return "'" + s.replace("'", "'\\''") + "'"


def create_tester_node(config: AppConfig):
    """Return a LangGraph node function for the tester agent."""

    llm = ChatOllama(
        model=config.ollama.model,
        base_url=config.ollama.base_url,
        temperature=0.2,
    )
    system_prompt = _load_system_prompt()
    workspace = config.workspace.resolved_path
    test_timeout = config.workflow.test_timeout_seconds

    prev_failure_sig: list[str] = []

    def tester_node(state: AgentState) -> dict:
        nonlocal prev_failure_sig

        iteration = state.get("iteration", 0)
        print(f"\n{'='*60}")
        print(f"  AGENT B (Tester) — iteration {iteration}")
        print(f"{'='*60}")

        preflight_err = _run_preflight(workspace, test_timeout)
        if preflight_err:
            print("  [preflight] App crashes on GET / — skipping test generation")
            print(f"  {preflight_err[:500]}")

            project_source = ""
            for fp, content in state.get("project_files", {}).items():
                project_source += f'<file path="{fp}">\n{content}\n</file>\n'

            error_feedback = (
                "APP CRASH — the application fails to start or crashes on "
                "GET /. No tests were run.\n\n"
                f"{preflight_err}\n\n"
                "Common causes:\n"
                "- Missing `app.set('view engine', 'ejs')` when using res.render()\n"
                "- Missing `express.json()` middleware\n"
                "- Calling .trim() on req.body.field without checking for undefined\n"
                "- Missing dependency in package.json\n\n"
                f"Here is your current source code:\n{project_source}\n"
                "Fix the crash and return ALL corrected project files."
            )
            return {
                "test_files": state.get("test_files") or {},
                "test_results": preflight_err,
                "test_passed": False,
                "error_feedback": error_feedback,
                "phase": "testing",
                "iteration": iteration + 1,
            }

        existing_tests = state.get("test_files") or {}

        stale = False
        if existing_tests and len(prev_failure_sig) >= _STALE_THRESHOLD:
            last_sigs = prev_failure_sig[-_STALE_THRESHOLD:]
            if len(set(last_sigs)) == 1 and last_sigs[0]:
                stale = True

        if existing_tests and not stale:
            print("  Reusing existing tests (stable target for coder)")
            test_files = existing_tests
            written = write_files(workspace, test_files)
            print(f"  Re-wrote {len(written)} test file(s)")
            for w in written:
                print(f"    - {w}")
        else:
            if stale:
                print("  [info] Same failures repeated — regenerating tests "
                      "with extra context")
                regen_context = (
                    f"Previous test failures:\n{prev_failure_sig[-1]}\n\n"
                    f"Previous test output:\n"
                    f"{_truncate(state.get('test_results', ''), 2000)}"
                )
                prev_failure_sig.clear()
            else:
                regen_context = ""

            user_msg = _build_user_message(state, regen_context)
            messages = [
                SystemMessage(content=system_prompt),
                HumanMessage(content=user_msg),
            ]

            response = llm.invoke(messages)
            test_files = _parse_file_blocks(response.content)

            if not test_files:
                print("  [warn] No <file> blocks found — wrapping raw output "
                      "as single test")
                test_files = {"__tests__/app.test.js": response.content}

            test_files = _sanitize_test_files(test_files)

            written = write_files(workspace, test_files)
            print(f"  Wrote {len(written)} test file(s)")
            for w in written:
                print(f"    - {w}")

        print("  Running: npm install && npm test ...")
        result = run_shell(
            "npm install --save-dev jest supertest 2>&1 && npm test 2>&1",
            cwd=workspace,
            timeout=test_timeout,
        )

        test_output = result.output
        passed = result.ok
        print(f"  Tests {'PASSED' if passed else 'FAILED'} "
              f"(exit code {result.exit_code})")
        if not passed:
            print(f"  Output (last 1500 chars):\n{test_output[-1500:]}")
            prev_failure_sig.append(_extract_failure_signature(test_output))
        else:
            prev_failure_sig.clear()

        error_feedback = ""
        if not passed:
            test_source_section = "\n\nHere are the test files your code must pass:\n"
            for fp, content in test_files.items():
                test_source_section += f'<file path="{fp}">\n{content}\n</file>\n'

            error_feedback = (
                "TEST FAILURE\n"
                f"Exit code: {result.exit_code}\n\n"
                f"Test output:\n{_truncate(test_output)}\n\n"
                f"{test_source_section}\n"
                "Read the test expectations carefully. "
                "Your code MUST return the exact status codes and response "
                "shapes that the tests expect. Fix ONLY the application code "
                "(not the tests). Return the complete corrected project files."
            )

        return {
            "test_files": test_files,
            "test_results": test_output,
            "test_passed": passed,
            "error_feedback": error_feedback,
            "phase": "testing",
            "iteration": iteration + (0 if passed else 1),
        }

    return tester_node
