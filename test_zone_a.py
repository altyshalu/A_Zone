import unittest
from pathlib import Path

import zone_a.agents as zone_a_agents
from zone_a import OutputStatus, ReviewLevel, SQLiteZoneAStore, StartupCandidate, ZoneAWorkflowEngine


class ZoneAWorkflowTests(unittest.TestCase):
    def setUp(self) -> None:
        self._old_enable_web_research = zone_a_agents.ENABLE_WEB_RESEARCH
        zone_a_agents.ENABLE_WEB_RESEARCH = False

    def tearDown(self) -> None:
        zone_a_agents.ENABLE_WEB_RESEARCH = self._old_enable_web_research

    def test_happy_path_reaches_external_scoring_handoff(self):
        engine = ZoneAWorkflowEngine()
        record = engine.ingest(
            StartupCandidate(
                source="referral",
                startup_name="North Star AI",
                website="https://northstar.ai",
                founder_email="ceo@northstar.ai",
                deck_text="B2B AI devtools startup. Seed stage. Team of 8. US market.",
                metadata={
                    "sector": "ai",
                    "business_model": "b2b",
                    "stage": "seed",
                    "team_size": 8,
                    "monthly_revenue_usd": 25000,
                    "monthly_growth_pct": 35,
                    "geography": "us",
                },
            )
        )

        self.assertEqual(record.output_status, OutputStatus.READY_FOR_EXTERNAL_SCORING)
        self.assertEqual(record.next_action, "send_to_existing_scoring_site")
        self.assertIsNotNone(record.external_scoring_handoff)
        self.assertEqual(record.external_scoring_handoff.status, "ready")
        self.assertEqual(record.source_payload["zone_a_runtime"]["agent_mode"], "heuristic")

    def test_external_sharing_adds_review_gate(self):
        engine = ZoneAWorkflowEngine()
        record = engine.ingest(
            StartupCandidate(
                source="inbound",
                startup_name="Fin Drift",
                website="https://findrift.com",
                deck_text="B2B fintech startup. Seed. Team of 5.",
                metadata={
                    "sector": "fintech",
                    "business_model": "b2b",
                    "stage": "seed",
                    "team_size": 5,
                    "monthly_revenue_usd": 12000,
                    "monthly_growth_pct": 20,
                },
            ),
            external_sharing_requested=True,
        )

        self.assertTrue(record.review_tasks)
        self.assertEqual(record.review_tasks[-1].level, ReviewLevel.REVIEW)
        self.assertEqual(record.review_tasks[-1].step, "handoff")

    def test_sensitive_or_contradictory_data_gets_parked(self):
        engine = ZoneAWorkflowEngine()
        record = engine.ingest(
            StartupCandidate(
                source="founder_form",
                startup_name="Stealth Loop",
                website="https://stealthloop.ai",
                deck_text="B2B AI startup under NDA with contradiction in reported pipeline.",
                metadata={
                    "sector": "ai",
                    "business_model": "b2b",
                    "stage": "pre-seed",
                    "monthly_growth_pct": 400,
                },
            )
        )

        self.assertEqual(record.output_status, OutputStatus.PARKED)
        self.assertTrue(any(task.level == ReviewLevel.ESCALATE for task in record.review_tasks))

    def test_duplicate_candidate_reuses_existing_record(self):
        engine = ZoneAWorkflowEngine()
        first = engine.ingest(
            StartupCandidate(
                source="referral",
                startup_name="Repeatable",
                website="https://repeatable.ai",
                deck_text="B2B AI startup.",
                metadata={"sector": "ai", "business_model": "b2b", "stage": "pre-seed"},
            )
        )
        second = engine.ingest(
            StartupCandidate(
                source="market_scan",
                startup_name="Repeatable Labs",
                website="https://repeatable.ai",
                deck_text="Same company from another source.",
                metadata={"sector": "ai", "business_model": "b2b", "stage": "pre-seed"},
            )
        )

        self.assertEqual(first.startup_id, second.startup_id)
        duplicate_events = [event for event in engine.store.events if event.event_type == "duplicate_detected"]
        self.assertEqual(len(duplicate_events), 1)

    def test_sqlite_store_persists_startup_and_events(self):
        db_path = Path("data/test_zone_a.sqlite3")
        if db_path.exists():
            db_path.unlink()
        engine = ZoneAWorkflowEngine(store=SQLiteZoneAStore(db_path))
        record = engine.ingest(
            StartupCandidate(
                source="inbound",
                startup_name="Persisted AI",
                website="https://persisted.ai",
                deck_text="B2B AI startup. Seed stage. Team of 7.",
                metadata={
                    "sector": "ai",
                    "business_model": "b2b",
                    "stage": "seed",
                    "team_size": 7,
                    "monthly_revenue_usd": 20000,
                    "monthly_growth_pct": 25,
                },
            )
        )
        store = engine.store
        loaded = store.get_by_website("https://persisted.ai")
        events = store.list_events(startup_id=record.startup_id)

        self.assertIsNotNone(loaded)
        self.assertEqual(loaded.startup_id, record.startup_id)
        self.assertEqual(loaded.output_status, OutputStatus.READY_FOR_EXTERNAL_SCORING)
        self.assertEqual(loaded.source_payload["zone_a_runtime"]["agent_mode"], "heuristic")
        self.assertGreater(len(events), 0)
        self.assertGreaterEqual(len(store.list_startups(limit=10)), 1)
        db_path.unlink()

    def test_unknown_agent_mode_falls_back_to_heuristic(self):
        engine = ZoneAWorkflowEngine(agent_mode="mystery")
        record = engine.ingest(
            StartupCandidate(
                source="inbound",
                startup_name="Fallback Mode",
                website="https://fallbackmode.ai",
                deck_text="B2B AI startup. Seed stage.",
                metadata={"sector": "ai", "business_model": "b2b", "stage": "seed"},
            )
        )

        self.assertEqual(record.source_payload["zone_a_runtime"]["agent_mode"], "mystery")
        self.assertEqual(record.source_payload["zone_a_runtime"]["orchestrator"], "heuristic")
