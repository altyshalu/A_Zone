"""Small demo entry point for the Zone A workflow."""

from zone_a import StartupCandidate, ZoneAWorkflowEngine


def main() -> None:
    engine = ZoneAWorkflowEngine()
    candidate = StartupCandidate(
        source="inbound_form",
        startup_name="Signal Forge",
        website="https://signalforge.ai",
        founder_email="founder@signalforge.ai",
        deck_text=(
            "Signal Forge is a B2B AI devtools startup. Pre-seed today, targeting seed in 6 months. "
            "Team of 6. US-based. Monthly revenue 18000. Monthly growth 28."
        ),
        metadata={
            "sector": "ai",
            "business_model": "b2b",
            "stage": "pre-seed",
            "geography": "us",
            "team_size": 6,
            "monthly_revenue_usd": 18000,
            "monthly_growth_pct": 28,
            "funding_stage": "pre-seed",
        },
    )

    record = engine.ingest(candidate, external_sharing_requested=False)
    print(f"Startup: {record.name}")
    print(f"State: {record.state.value}")
    print(f"Output: {record.output_status.value if record.output_status else 'unknown'}")
    print(f"Agent mode: {record.source_payload.get('zone_a_runtime', {}).get('agent_mode', 'unknown')}")
    print(f"Confidence: {record.confidence:.2f}")
    if record.external_scoring_handoff:
        print(f"Handoff status: {record.external_scoring_handoff.status}")
        print(f"Handoff target: {record.external_scoring_handoff.target}")
    print(f"Review tasks: {[task.level.value for task in record.review_tasks]}")
    print(f"Events: {len(engine.store.events)}")


if __name__ == "__main__":
    main()
