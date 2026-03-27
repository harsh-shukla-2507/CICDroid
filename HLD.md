# CICDroid — High Level Design (HLD)

---

## 1. Project Overview

**CICDroid** is a multi-agent CI/CD orchestrator that takes a natural-language description of a Node.js application and autonomously generates the code, writes tests, runs them, deploys the app locally, and verifies it — all without human intervention. If any stage fails, it loops back and self-corrects, up to a configurable retry limit.

**Goal**: Turn a plain English prompt like *"Create an Express.js REST API for a todo list"* into a fully working, tested, and deployed application.

---

## 2. System Architecture

```
┌─────────────────────────────────────────────────────────────────────┐
│                         USER (CLI)                                  │
│         python -m src.main "Build a todo REST API"                  │
└──────────────────────────┬──────────────────────────────────────────┘
                           │
                    ┌──────▼──────┐
                    │  main.py    │  Parses args, loads config,
                    │ (Entrypoint)│  cleans workspace, invokes graph
                    └──────┬──────┘
                           │
                    ┌──────▼──────┐
                    │  config.py  │  Loads config.yaml → AppConfig
                    └──────┬──────┘
                           │
                    ┌──────▼───────┐
                    │  graph.py    │  Builds LangGraph StateGraph
                    │(Orchestrator)│  Wires agents + conditional edges
                    └──────┬───────┘
                           │
          ┌────────────────┼────────────────┐
          │                │                │
   ┌──────▼──────┐  ┌─────▼──────┐  ┌──────▼──────┐
   │  Agent A    │  │  Agent B   │  │  Agent C    │
   │  (Coder)    │  │  (Tester)  │  │  (Deployer) │
   │  LLM-based  │  │  LLM-based │  │  Procedural │
   └──────┬──────┘  └─────┬──────┘  └──────┬──────┘
          │                │                │
          │         ┌──────▼──────┐         │
          └────────►│   Tools     │◄────────┘
                    │ file_ops    │
                    │ shell_runner│
                    └──────┬──────┘
                           │
                    ┌──────▼──────┐
                    │  workspace/ │  Node.js project sandbox
                    │  (on disk)  │
                    └─────────────┘
```

---

## 3. Component Breakdown

### 3.1 Entry Point (`src/main.py`)

| Aspect | Details |
|---|---|
| **Responsibility** | CLI interface, orchestration bootstrap |
| **Inputs** | User prompt (string), optional `--config` path, `--clean`/`--no-clean` flag |
| **Flow** | Load config → clean workspace → build graph → create initial state → `app.invoke()` → print result → exit code 0 or 1 |

### 3.2 Configuration (`src/config.py` + `config.yaml`)

Typed, immutable dataclass hierarchy:

```
AppConfig
├── OllamaConfig
│   ├── model: str          ("qwen2.5-coder:14b")
│   └── base_url: str       ("http://localhost:11434")
├── WorkflowConfig
│   ├── max_iterations: int  (5)
│   ├── test_timeout_seconds: int (120)
│   ├── deploy_timeout_seconds: int (30)
│   └── deploy_port: int    (3000)
└── WorkspaceConfig
    └── path: str            ("./workspace")
```

Config resolution order: CLI `--config` flag → `CICDROID_CONFIG` env var → `./config.yaml` → built-in defaults.

### 3.3 Shared State (`src/state.py`)

All agents read from and write to a single `AgentState` TypedDict that flows through the graph:

```
AgentState
├── user_prompt: str              Original user request
├── project_files: dict[str,str]  Generated app source (path → content)
├── test_files: dict[str,str]     Generated test source (path → content)
├── test_results: str             stdout/stderr from npm test
├── test_passed: bool             Did the last test run succeed?
├── deploy_log: str               stdout/stderr from deploy step
├── deploy_success: bool          Did the health check pass?
├── error_feedback: str           Error context for the coder on retry
├── iteration: int                Current retry count (starts at 0)
├── max_iterations: int           Safety cap (default: 5)
├── messages: list (add_messages) LangGraph message accumulator
└── phase: str                    Current stage label for logging
```

### 3.4 Orchestrator (`src/graph.py`)

**Technology**: LangGraph `StateGraph`

**Graph topology**:

```
                        ┌────────────────────────────────────────┐
                        │                                        │
  ┌──────────┐    ┌─────▼─────┐    ┌────────────┐         ┌─────┴──┐
  │  START    ├───►│  CODER    ├───►│  TESTER    ├──pass──►│DEPLOYER│
  └──────────┘    │ (Agent A) │    │ (Agent B)  │         │(Agent C)│
                  └─────▲─────┘    └─────┬──────┘         └────┬───┘
                        │                │                      │
                        │    fail        │          fail        │
                        │  (iter < max)  │        (iter < max)  │
                        └────────────────┘                      │
                        │                                       │
                        └───────────────────────────────────────┘
                                                                │
                                                          ┌─────▼───┐
                          max_retries (from either) ─────►│   END   │
                          success (from deployer)   ─────►│         │
                                                          └─────────┘
```

**Routing logic**:

| After Node | Condition | Next Node |
|---|---|---|
| Tester | `test_passed == True` | Deployer |
| Tester | `test_passed == False` and `iteration < max` | Coder (retry) |
| Tester | `iteration >= max` | END |
| Deployer | `deploy_success == True` | END |
| Deployer | `deploy_success == False` and `iteration < max` | Coder (retry) |
| Deployer | `iteration >= max` | END |

---

## 4. Agent Design

### 4.1 Agent A — Coder (`src/agents/coder.py`)

```
┌─────────────────────────────────────────────────────┐
│                    CODER AGENT                      │
│                                                     │
│  Input:  user_prompt OR error_feedback              │
│          + existing project_files (on retry)        │
│                                                     │
│  ┌─────────────┐    ┌────────────┐    ┌──────────┐  │
│  │ Build human │───►│ ChatOllama │───►│ Parse    │  │
│  │ message     │    │ (LLM call) │    │ <file>   │  │
│  │             │    │ temp=0.2   │    │ blocks   │  │
│  └─────────────┘    └────────────┘    └────┬─────┘  │
│                                            │        │
│  ┌──────────────────┐    ┌─────────────────▼──────┐ │
│  │ Filter out test  │◄───┤ Fallback: parse fences │ │
│  │ files            │    │ (if no <file> blocks)  │ │
│  └────────┬─────────┘    └────────────────────────┘ │
│           │                                         │
│  ┌────────▼─────────┐                               │
│  │ write_files()    │  → workspace/                 │
│  └──────────────────┘                               │
│                                                     │
│  Output: project_files, phase="coding"              │
└─────────────────────────────────────────────────────┘
```

| Aspect | Details |
|---|---|
| **Type** | LLM-based (generative) |
| **LLM** | ChatOllama via LangChain (`qwen2.5-coder:14b`) |
| **System Prompt** | `coder_system.md` — rules for Express.js output format |
| **First run** | Receives `user_prompt`, generates full project from scratch |
| **Retry** | Receives `error_feedback` + existing `project_files`, fixes issues |
| **Output parsing** | Regex extracts `<file path="...">` blocks; fallback parses markdown fences |
| **Safety** | Filters out test files (test generation is Agent B's job) |

**Mandatory code requirements enforced by the system prompt:**

| Requirement | Why |
|---|---|
| `express.json()` + `express.urlencoded()` middleware | Supertest sends JSON; HTML forms send urlencoded — both must work |
| `app.set('view engine', 'ejs')` for template apps | Without this, `res.render()` crashes with a 500 error |
| Defensive body field access: `(req.body.field \|\| '').trim()` | Prevents `TypeError` when body parser doesn't populate the field |
| Export `_resetForTests()` function | Clears in-memory state so tests can run in isolation |

### 4.2 Agent B — Tester (`src/agents/tester.py`)

```
┌──────────────────────────────────────────────────────────┐
│                    TESTER AGENT                          │
│                                                          │
│  Input:  project_files (source code from Agent A)        │
│          + existing test_files (on retry, if stable)     │
│                                                          │
│  ┌──────────────────────────────────────────────────┐    │
│  │ Step 0: PRE-FLIGHT SMOKE TEST                    │    │
│  │                                                  │    │
│  │  npm install → boot app → GET / → check status   │    │
│  │                                                  │    │
│  │  If 500 → SKIP test generation entirely          │    │
│  │         → Send crash diagnostics to Coder        │    │
│  │  If 200 → Continue to test generation            │    │
│  └────────────────────────┬─────────────────────────┘    │
│                           │ (app boots OK)               │
│  ┌──────────────────────────────────────────────────┐    │
│  │ Step 1: Decision — Reuse tests OR Regenerate?    │    │
│  │                                                  │    │
│  │  - First run         → Generate new tests        │    │
│  │  - Retry (stable)    → Reuse existing tests      │    │
│  │  - Stale failures*   → Regenerate with context   │    │
│  └────────────────────────┬─────────────────────────┘    │
│                           │                              │
│  ┌────────────────────────▼─────────────────────────┐    │
│  │ Step 2: (If generating) LLM → Parse → Sanitize  │    │
│  └────────────────────────┬─────────────────────────┘    │
│                           │                              │
│  ┌────────────────────────▼──────┐                       │
│  │ Step 3: write_files() → workspace/                │   │
│  └────────────────────────┬──────┘                       │
│                           │                              │
│  ┌────────────────────────▼─────────────────────────┐    │
│  │ Step 4: run_shell("npm install && npm test")     │    │
│  │         timeout: 120s                            │    │
│  └────────────────────────┬─────────────────────────┘    │
│                           │                              │
│  ┌────────────────────────▼──────┐                       │
│  │ Step 5: Evaluate pass/fail    │                       │
│  │ Build error_feedback if fail  │                       │
│  └───────────────────────────────┘                       │
│                                                          │
│  Output: test_files, test_results, test_passed,          │
│          error_feedback, iteration (incremented on fail)  │
└──────────────────────────────────────────────────────────┘
```

**Pre-flight smoke test**: Before generating any tests, the tester installs dependencies, boots the app, and hits `GET /`. If the app returns a 500-class error, it skips LLM test generation entirely and sends precise crash diagnostics to the coder (e.g., "missing `app.set('view engine', 'ejs')`"). This saves an LLM call and gives the coder much more actionable feedback than "4 of 4 tests failed".

**Test sanitizer**: LLM-generated tests are automatically cleaned before being written to disk. The sanitizer removes known anti-patterns:

| Anti-pattern | Issue | Fix |
|---|---|---|
| `expect(...).toContain('')` | Always passes (empty string is in every string) | Line removed |
| `expect(...).not.toContain('')` | Always fails | Line removed |
| `expect(...).not.toContain('<li>')` | Fragile empty-state assertion — breaks when other tests leak data | Line commented out |
| `headers.location.split(...)` | Crashes when Location is undefined (supertest follows redirects) | Line commented out |

**Test isolation**: The tester prompt mandates a top-level `beforeEach` that calls `app._resetForTests()` to clear in-memory state. This prevents data leaking between tests, which was a major source of false failures for HTML apps.

**Stale-failure recovery**: If the exact same test names fail for 2 consecutive iterations, the tests themselves are regenerated with extra context about what went wrong — breaking out of fix loops where the tests, not the code, are the real problem.

| Aspect | Details |
|---|---|
| **Type** | LLM-based (generative) + shell execution |
| **System Prompt** | `tester_system.md` — rules for Jest/Supertest, self-contained tests, state reset |
| **Pre-flight** | Boots app and checks `GET /` before generating tests; short-circuits on 500 errors |
| **Sanitizer** | Removes `toContain('')`, `not.toContain('<li>')`, `headers.location.split` anti-patterns |
| **Test reuse strategy** | Keeps tests stable across retries so the coder has a fixed target |
| **Test runner** | `npm install --save-dev jest supertest && npm test` via `run_shell()` |
| **Error feedback** | Includes test output + test source code so the coder knows exactly what to fix |

### 4.3 Agent C — Deployer (`src/agents/deployer.py`)

```
┌──────────────────────────────────────────────────────────┐
│                   DEPLOYER AGENT                         │
│                                                          │
│  Input: project_files (tests already passed)             │
│                                                          │
│  ┌──────────────────────────────────────────┐            │
│  │ Step 1: npm install                      │            │
│  │         (subprocess.run, timeout: 30s)   │            │
│  │         Fail? → error_feedback → Coder   │            │
│  └────────────────────┬─────────────────────┘            │
│                       │ success                          │
│  ┌────────────────────▼─────────────────────┐            │
│  │ Step 2: npm start                        │            │
│  │         (subprocess.Popen, background)   │            │
│  │         Wait 3s, check if still alive    │            │
│  │         Crashed? → error_feedback → Coder│            │
│  └────────────────────┬─────────────────────┘            │
│                       │ alive                            │
│  ┌────────────────────▼─────────────────────┐            │
│  │ Step 3: Health Check                     │            │
│  │         GET http://localhost:3000/        │            │
│  │         Retries: 5, Delay: 2s each       │            │
│  │         Expect: HTTP 200                 │            │
│  └────────────────────┬─────────────────────┘            │
│                       │                                  │
│  ┌────────────────────▼──────┐                           │
│  │ Step 4: Kill process      │                           │
│  │         (SIGTERM → SIGKILL)│                          │
│  └───────────────────────────┘                           │
│                                                          │
│  Output: deploy_log, deploy_success, error_feedback      │
└──────────────────────────────────────────────────────────┘
```

| Aspect | Details |
|---|---|
| **Type** | Procedural (no LLM) |
| **Steps** | `npm install` → `npm start` (background) → HTTP health check → kill process |
| **Health check** | `GET /` expecting HTTP 200, up to 5 retries with 2s delay |
| **Process cleanup** | SIGTERM with 5s grace → SIGKILL fallback |

---

## 5. Tool Layer

```
src/tools/
├── file_ops.py        Workspace file I/O
│   ├── write_files()     Write dict[path→content] to workspace
│   ├── read_files()      Glob-based file reader (excludes node_modules)
│   └── clean_workspace() Wipe workspace (preserves .gitkeep)
│
└── shell_runner.py    Safe subprocess execution
    ├── run_command()     Execute list[str] args (no shell)
    ├── run_shell()       Execute shell script string via /bin/sh
    └── RunResult         Dataclass: exit_code, stdout, stderr, ok, output
```

---

## 6. Data Flow (End-to-End Sequence)

```
User Prompt
    │
    ▼
┌────────────────────────────────────────────────────────────────────┐
│ Iteration 0                                                        │
│                                                                    │
│  CODER receives: user_prompt                                       │
│    └─► LLM generates project files                                 │
│    └─► Writes to workspace/                                        │
│    └─► State: project_files = {...}                                │
│                                                                    │
│  TESTER receives: project_files                                    │
│    └─► LLM generates test files                                    │
│    └─► Writes tests to workspace/                                  │
│    └─► Runs: npm install && npm test                               │
│    └─► If PASS → proceed to DEPLOYER                               │
│    └─► If FAIL → build error_feedback, iteration++, → back to CODER│
│                                                                    │
│  DEPLOYER receives: project_files (tests passed)                   │
│    └─► npm install → npm start → health check GET /                │
│    └─► If 200 OK → deploy_success=True → END (exit 0)             │
│    └─► If FAIL → build error_feedback, iteration++, → back to CODER│
└────────────────────────────────────────────────────────────────────┘

(Repeats up to max_iterations=5, then exits with failure)
```

---

## 7. Technology Stack

| Layer | Technology | Purpose |
|---|---|---|
| **Orchestration** | LangGraph (`StateGraph`) | Declarative agent workflow with conditional edges |
| **LLM Framework** | LangChain + langchain-ollama | LLM abstraction, message types, model binding |
| **LLM Runtime** | Ollama (`qwen2.5-coder:14b`) | Local LLM inference (no cloud API needed) |
| **Configuration** | PyYAML + Python dataclasses | Typed, immutable config from YAML |
| **Validation** | Pydantic | Data validation (transitive via LangChain) |
| **HTTP Client** | Requests | Health check during deployment |
| **Target Runtime** | Node.js + Express.js | Generated application platform |
| **Test Framework** | Jest + Supertest | Generated test framework |
| **Language** | Python 3.11+ | Agent/orchestrator code |

---

## 8. Directory Structure

```
CICDroid/
├── config.yaml                 # Runtime configuration
├── requirements.txt            # Python dependencies
├── README.md                   # Documentation
│
├── src/
│   ├── __init__.py
│   ├── __main__.py             # python -m src support
│   ├── main.py                 # CLI entry point
│   ├── config.py               # Config loading + typed dataclasses
│   ├── state.py                # AgentState TypedDict
│   ├── graph.py                # LangGraph orchestration
│   │
│   ├── agents/
│   │   ├── coder.py            # Agent A — code generation/fixing
│   │   ├── tester.py           # Agent B — test generation + execution
│   │   └── deployer.py         # Agent C — deploy + health check
│   │
│   ├── prompts/
│   │   ├── coder_system.md     # System prompt for Agent A
│   │   ├── tester_system.md    # System prompt for Agent B
│   │   └── deployer_system.md  # (Unused — Agent C is procedural)
│   │
│   └── tools/
│       ├── file_ops.py         # Workspace file I/O
│       └── shell_runner.py     # Subprocess execution
│
├── tests/
│   ├── test_graph.py           # Unit tests for routing logic
│   └── test_tools.py           # Unit tests for tools
│
└── workspace/                  # Sandbox for generated Node.js app
    └── .gitkeep
```

---

## 9. Key Design Decisions

| Decision | Rationale |
|---|---|
| **LangGraph over raw loops** | Declarative graph makes the workflow visible, testable, and extensible. Adding a new agent is just adding a node + edges. |
| **Local LLM (Ollama)** | Zero cloud dependency, no API keys, runs offline. Model is swappable via config. |
| **Separate test agent** | Separation of concerns — the coder doesn't know what tests look like; the tester doesn't fix code. This creates a natural adversarial dynamic that improves quality. |
| **Procedural deployer (no LLM)** | Deployment is deterministic — `npm install`, `npm start`, HTTP check. An LLM adds no value here, only latency and unpredictability. |
| **Pre-flight smoke test** | Boots the app and hits `GET /` before generating tests. If the app itself is broken (500), there's no point wasting an LLM call to generate tests — send precise crash diagnostics to the coder instead. |
| **Test isolation via `_resetForTests()`** | In-memory state leaks between tests in the same process. Requiring the coder to export a state-clearing function and the tester to call it in `beforeEach` eliminates a major class of false test failures. |
| **Test sanitizer** | Local LLMs repeatedly generate known anti-patterns (empty-string assertions, fragile `<li>` checks, unsafe header parsing). Automatically removing these before execution avoids wasting retries on test-side bugs. |
| **Test reuse on retries** | Keeping tests stable gives the coder a fixed target, preventing oscillation between changing code and changing tests. |
| **Stale-failure recovery** | If the same tests fail 2+ times in a row, the tests themselves may be the problem — regenerate them with richer context. |
| **Shared state (not message passing)** | A single typed dictionary is simpler than inter-agent messaging and naturally fits LangGraph's model. |
| **Workspace isolation** | All generated code lives in `./workspace/`, cleanly separable from the Python orchestrator code. |

---

## 10. Failure Modes and Resilience

| Failure | Handling |
|---|---|
| LLM returns no `<file>` blocks | Fallback parser extracts code from markdown fences |
| LLM generates test files in coder output | Filtered out by `_is_test_file()` |
| App crashes on `GET /` (500 error) | **Pre-flight smoke test** catches this before test generation; sends crash diagnostics with common causes (missing view engine, middleware, etc.) directly to coder — no LLM call wasted |
| Tests fail | Error feedback (test output + test source) sent back to coder |
| Test data leaks between tests | `_resetForTests()` export clears in-memory state; tester prompt mandates `beforeEach` reset |
| LLM generates broken test assertions | **Test sanitizer** removes `toContain('')`, `not.toContain('<li>')`, unsafe `headers.location.split` patterns before writing to disk |
| Deploy `npm install` fails | Error feedback sent to coder to fix `package.json` |
| App crashes on startup | Error feedback with crash log sent to coder |
| Health check fails (non-200) | Error feedback with HTTP status sent to coder |
| Infinite loop risk | Hard cap at `max_iterations` (default 5); graph routes to END |
| Shell command hangs | Configurable timeouts on all subprocess calls |
| Stale test failures | Auto-regeneration of test suite after 2 identical failure signatures |

---

## 11. Extensibility Points

The design is modular and can be extended by:

1. **Adding new agents** — e.g., a "Reviewer" node between Coder and Tester for code quality checks
2. **Swapping the LLM** — change `model` in `config.yaml` to any Ollama-supported model
3. **Supporting other languages** — replace prompts and tools to target Python/Go/etc. instead of Node.js
4. **Cloud deployment** — replace the Deployer with a node that pushes to Docker/K8s instead of running locally
5. **Parallel agents** — LangGraph supports fan-out/fan-in patterns if multiple independent tasks are needed
