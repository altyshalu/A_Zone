"""Rich terminal runner for Zone A."""

from __future__ import annotations

import argparse
import json

from rich.console import Console
from rich.panel import Panel
from rich.table import Table

from zone_a import SQLiteZoneAStore, StartupCandidate, ZoneAWorkflowEngine
from zone_a.settings import DEFAULT_AGENT_MODE, ZONE_A_SQLITE_PATH, normalize_agent_mode


console = Console()


def main() -> None:
    parser = argparse.ArgumentParser(description="Run Zone A from the terminal.")
    parser.add_argument("--name", required=True, help="Startup name")
    parser.add_argument("--website", required=True, help="Startup website")
    parser.add_argument("--source", default="terminal", help="Source label")
    parser.add_argument("--agent-mode", default=DEFAULT_AGENT_MODE, help="heuristic or hermes")
    parser.add_argument("--sector", default="", help="Sector")
    parser.add_argument("--business-model", default="", help="Business model")
    parser.add_argument("--stage", default="", help="Startup stage")
    parser.add_argument("--team-size", type=int, default=None, help="Team size")
    parser.add_argument("--monthly-revenue-usd", type=int, default=None, help="Monthly revenue")
    parser.add_argument("--monthly-growth-pct", type=int, default=None, help="Monthly growth percent")
    parser.add_argument("--deck-text", default="", help="Deck text or summary")
    parser.add_argument("--external-sharing", action="store_true", help="Simulate external handoff request")
    args = parser.parse_args()

    metadata = {
        "sector": args.sector or None,
        "business_model": args.business_model or None,
        "stage": args.stage or None,
        "team_size": args.team_size,
        "monthly_revenue_usd": args.monthly_revenue_usd,
        "monthly_growth_pct": args.monthly_growth_pct,
    }
    metadata = {key: value for key, value in metadata.items() if value is not None}

    candidate = StartupCandidate(
        source=args.source,
        startup_name=args.name,
        website=args.website,
        deck_text=args.deck_text or None,
        metadata=metadata,
    )
    engine = ZoneAWorkflowEngine(
        store=SQLiteZoneAStore(ZONE_A_SQLITE_PATH),
        agent_mode=normalize_agent_mode(args.agent_mode),
    )
    record = engine.ingest(candidate, external_sharing_requested=args.external_sharing)

    summary = Table(title="Zone A Result")
    summary.add_column("Field", style="bold cyan")
    summary.add_column("Value", style="white")
    summary.add_row("Startup", record.name)
    summary.add_row("State", record.state.value)
    summary.add_row("Output", record.output_status.value if record.output_status else "unknown")
    summary.add_row("Agent Mode", record.source_payload.get("zone_a_runtime", {}).get("agent_mode", "unknown"))
    summary.add_row("Confidence", f"{record.confidence:.2f}")
    summary.add_row("Next Action", record.next_action or "unknown")
    if record.external_scoring_handoff is not None:
        summary.add_row("Handoff Status", record.external_scoring_handoff.status)
        summary.add_row("Handoff Target", record.external_scoring_handoff.target)

    review = Table(title="Review Tasks")
    review.add_column("Level", style="bold")
    review.add_column("Step")
    review.add_column("Reason")
    if record.review_tasks:
        for task in record.review_tasks:
            review.add_row(task.level.value, task.step, task.reason)
    else:
        review.add_row("none", "-", "No review tasks")

    events_table = Table(title="Latest Events")
    events_table.add_column("Event", style="bold magenta")
    events_table.add_column("Detail", overflow="fold")
    for event in engine.store.list_events(startup_id=record.startup_id, limit=8):
        events_table.add_row(event.event_type, json.dumps(event.detail, ensure_ascii=False))

    console.print(summary)
    console.print(review)
    console.print(events_table)
    console.print(Panel(json.dumps(record.to_dict(), indent=2, ensure_ascii=False), title="Stored Record"))


if __name__ == "__main__":
    main()
