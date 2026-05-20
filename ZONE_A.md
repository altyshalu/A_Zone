# Zone A Automation

This repo now contains an isolated `zone_a/` package that implements the ABRT Zone A conveyor up to external scoring handoff:

`trigger -> intake -> schema validation -> enrichment -> validation -> QA -> policy gate -> external handoff`

## Files

- `zone_a/models.py`
  Domain models, statuses, handoff payloads, review tasks, and events.
- `zone_a/agents.py`
  Bounded agent interfaces plus default heuristic agents and Hermes-backed agent adapters.
- `zone_a/engine.py`
  Deterministic workflow engine, event log, policy gates, handoff preparation, and output routing.
- `zone_a/persistence.py`
  In-memory and SQLite-backed stores for startup records and event logs.
- `zone_a_demo.py`
  Small runnable demo.
- `zone_a_app.py`
  FastAPI app with HTML dashboard and JSON API.
- `zone_a_dashboard.py`
  Uvicorn launcher for the FastAPI dashboard.
- `zone_a_cli.py`
  Rich terminal runner for manual tests.
- `test_zone_a.py`
  Tests for happy path, review, escalation, and dedupe.

## Core Rule

Code handles deterministic logic:

- schema validation
- duplicate detection
- policy gates
- confidence thresholds
- retry-safe state transitions
- event logging

Agents handle reasoning-heavy tasks:

- sourcing normalization
- intake extraction
- public enrichment
- contradiction detection
- QA/trust summary
- founder feedback drafting

## Agent Modes

Zone A can run in two modes:

- `heuristic`
  Local fallback logic with no external model calls.
- `hermes`
  Uses Hermes-backed role agents for sourcing, intake, enrichment, validation, QA, and founder feedback.

To enable Hermes mode, set:

- `ZONE_A_HERMES_API_BASE`
- `ZONE_A_HERMES_API_KEY`
- `ZONE_A_HERMES_MODEL`

Optional:

- `ZONE_A_AGENT_MODE=hermes`
- `ZONE_A_HERMES_TIMEOUT_SECONDS=45`

## Run

```bash
uv run python -m unittest test_zone_a.py
uv run python zone_a_demo.py
uv run python zone_a_dashboard.py
uv run python zone_a_cli.py --name "Signal Forge" --website https://signalforge.ai --source manual --sector ai --business-model b2b --stage pre-seed --team-size 6 --monthly-revenue-usd 18000 --monthly-growth-pct 28 --deck-text "B2B AI devtools startup."
```

## Database

The dashboard and CLI now persist to SQLite at:

`data/zone_a.sqlite3`

Main tables:

- `startups`
- `startup_events`
- `startup_review_tasks`
- `startup_documents`
- `founder_feedback_drafts`
