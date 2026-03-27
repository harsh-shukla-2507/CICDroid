# CICDroid - Multi-Agent CI/CD Orchestrator

A cyclic multi-agent workflow that generates Node.js/Express web apps (REST APIs and HTML/EJS websites), tests them with Jest, and deploys them locally — all powered by a local LLM via Ollama.

## Architecture

```
User Prompt → Agent A (Coder) → Agent B (Tester) → Agent C (Deployer) → Done
                  ↑                    |                    |
                  +--- (on failure) ---+--------------------+
```

- **Agent A (Coder)** — Generates or fixes Express.js code based on the user prompt or error feedback. Enforces middleware setup, view engine configuration, defensive coding, and test isolation hooks.
- **Agent B (Tester)** — Runs a pre-flight smoke test (`GET /`), then generates Jest tests via LLM, sanitizes known anti-patterns, and executes the suite. Reuses tests on retries to give the coder a stable target.
- **Agent C (Deployer)** — Starts the application locally and performs an HTTP health check.

If tests fail or deployment fails, the error feedback is sent back to Agent A for a fix. This loop continues until success or the maximum iteration count is reached.

## Key Features

- **Pre-flight smoke test** — Before generating tests, the tester boots the app and hits `GET /`. If the app crashes (500), it skips test generation and sends precise diagnostics to the coder, saving an LLM call.
- **Test isolation** — The coder exports a `_resetForTests()` function; tests call it in `beforeEach` to clear in-memory state between runs.
- **Test sanitizer** — Automatically removes broken LLM-generated assertions (`toContain('')`, fragile `<li>` checks, unsafe `headers.location.split`) before execution.
- **Stale-failure recovery** — If the same tests fail 2+ times in a row, the test suite is regenerated with richer context.

## Prerequisites

1. **Python 3.11+**
2. **Node.js 18+** and **npm**
3. **Ollama** — <https://ollama.ai>
4. Pull a coding model:
   ```bash
   ollama pull qwen2.5-coder:14b
   ```

## Setup

```bash
python -m venv venv
source venv/bin/activate
pip install -r requirements.txt
```

## Usage

```bash
# REST API
python -m src "Create an Express.js REST API for a todo list"

# HTML web app with EJS templates
python -m src "Create a todo list web application with HTML pages served by Express. Use EJS templates and style it with modern CSS."
```

## Configuration

Edit `config.yaml` to change the Ollama model, port, timeouts, or iteration limits.

```yaml
ollama:
  model: "qwen2.5-coder:14b"
  base_url: "http://localhost:11434"
workflow:
  max_iterations: 5
  test_timeout_seconds: 120
  deploy_timeout_seconds: 30
  deploy_port: 3000
workspace:
  path: "./workspace"
```
