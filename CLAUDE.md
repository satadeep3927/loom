# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Project Overview

Loom is a Python durable workflow orchestration engine inspired by Temporal. It uses event sourcing to provide deterministic workflow execution with automatic recovery and replay. Workflows are defined with `@workflow`/`@step` decorators; side effects go in `@activity`-decorated functions. All state changes are persisted as immutable events to SQLite (or DuckDB) for crash recovery.

## Commands

```bash
# Install editable
pip install -e .

# Run all tests with coverage
pytest

# Run a single test file
pytest tests/test_engine.py

# Lint
ruff check .

# Format
black .
isort .

# Type check
mypy .

# CLI
loom init          # Initialize database
loom worker        # Start worker (4 concurrent processors by default)
loom web           # Start FastAPI dashboard on :8000
loom list          # List workflows
loom inspect <id>  # Inspect a workflow
loom stats         # Database statistics
```

## Architecture

### Execution Model

1. User calls `Workflow.start(input)` → creates workflow row + `WORKFLOW_STARTED` event + a STEP task in the task queue
2. Worker (`WorkflowWorker`) polls `claim_task()` → picks up STEP/ACTIVITY/TIMER tasks
3. For STEP tasks: `Engine.replay_until_block()` replays event history, executing workflow steps until hitting a blocking operation (`ctx.activity()`, `ctx.sleep()`, `ctx.wait_until_signal()`)
4. Blocking operations emit events (`ACTIVITY_SCHEDULED`, `TIMER_SCHEDULED`) and raise `StopReplay` to suspend execution
5. When an activity completes, `rotate_workflow_driver()` enqueues a new STEP task, causing the engine to replay from the beginning — but this time the activity result is in history, so execution continues past it
6. Steps run sequentially; the engine discovers them via `_discover_workflow_steps()` which inspects `@step`-decorated methods

### Key Invariant: Determinism

Workflow steps must be deterministic — no `random`, `datetime.now()`, or direct I/O. All non-deterministic work goes through activities. During replay, the engine matches emitted events against history; mismatches raise `NonDeterministicWorkflowError`.

**Never catch `StopReplay` or `Exception`/bare `except` in workflow steps** — `StopReplay` is internal control flow used to suspend at blocking operations.

### Package Layout

- `loom/core/engine.py` — Replay engine (`replay_until_block`, `replay_activity`)
- `loom/core/context.py` — `WorkflowContext`: the `ctx` object passed to steps, manages cursor over event history, handles `activity()`/`sleep()`/`wait_until_signal()`
- `loom/core/state.py` — `StateProxy`: `ctx.state.set()`/`update()`/`batch()` — each emits a `STATE_SET` or `STATE_UPDATE` event
- `loom/core/handle.py` — `WorkflowHandle`: returned by `start()`, provides `status()`/`result()`/`cancel()`/`signal()`
- `loom/core/worker.py` — `WorkflowWorker`: concurrent task processor with graceful shutdown
- `loom/core/runner.py` — `run_once()`: claims one task, dispatches to engine by kind (STEP/ACTIVITY/TIMER)
- `loom/database/db.py` — SQLite implementation via aiosqlite with retry logic for lock contention (WAL mode, 30s busy_timeout)
- `loom/database/base.py` — `DatabaseBackend` ABC — implement this to add new storage backends
- `loom/database/duckdb_backend.py` — DuckDB backend (in progress)
- `loom/decorators/` — `@workflow`, `@step`, `@activity` decorators that register metadata on functions
- `loom/common/workflow.py` — `workflow_registry()`: resolves `(module, name)` → workflow class
- `loom/common/activity.py` — `load_activity()`: resolves `(module, func)` → activity function
- `loom/schemas/` — TypedDict schemas for events, tasks, activities, workflows
- `loom/web/` — FastAPI dashboard with SSE streaming, REST API for workflows/tasks/events/logs
- `loom/cli/cli.py` — Click-based CLI
- `loom/migrations/` — Numbered SQL migrations (up/down) for SQLite and DuckDB

### Database Configuration

Config lives in `loom.toml` at project root. Currently supports `backend = "sqlite"` (default) or `"duckdb"`. Data is stored in `.loom/LOG` (SQLite) or `.loom/loom.duckdb` (DuckDB).

### Event Types

`WORKFLOW_STARTED`, `WORKFLOW_COMPLETED`, `WORKFLOW_FAILED`, `STATE_SET`, `STATE_UPDATE`, `ACTIVITY_SCHEDULED`, `ACTIVITY_COMPLETED`, `ACTIVITY_FAILED`, `TIMER_SCHEDULED`, `TIMER_FIRED`, `SIGNAL_RECEIVED`, `STEP_START`, `STEP_END`, `WORKFLOW_CANCELLED`

### State Management API

- `ctx.state.set(key, value)` — single key, emits `STATE_SET`
- `ctx.state.update(fn)` — replaces entire state, emits `STATE_UPDATE`
- `async with ctx.state.batch()` — collects multiple `set()` calls into one `STATE_UPDATE`

### Testing

Tests use a temp SQLite file via `test_db` fixture in `conftest.py`. `pytest-asyncio` with `asyncio_mode = "auto"`. All tests run with `--cov=loom --cov-report=term-missing`.
