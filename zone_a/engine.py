"""Deterministic workflow engine for Zone A."""

from __future__ import annotations

from hashlib import sha1

from .agents import ZoneAAgentSuite, resolve_agent_suite
from .models import ExternalScoringHandoff, OutputStatus, ReviewLevel, ReviewTask, StartupCandidate, StartupRecord, StartupState
from .persistence import InMemoryZoneAStore, ZoneAStore


class ZoneAWorkflowEngine:
    """Runs the Zone A conveyor from raw signal to external scoring handoff."""

    def __init__(
        self,
        store: ZoneAStore | None = None,
        agents: ZoneAAgentSuite | None = None,
        agent_mode: str = "heuristic",
    ) -> None:
        self.store = store or InMemoryZoneAStore()
        self.agent_mode = agent_mode
        self.agents = agents or resolve_agent_suite(agent_mode)

    def ingest(self, candidate: StartupCandidate, external_sharing_requested: bool = False) -> StartupRecord:
        sourced_candidate = self.agents.sourcing.source(candidate)
        startup_id = self._make_startup_id(sourced_candidate.website, sourced_candidate.startup_name)
        self.store.emit(startup_id, "trigger_received", {"source": sourced_candidate.source})

        duplicate = self.store.get_by_website(sourced_candidate.website)
        if duplicate is not None:
            self.store.emit(startup_id, "duplicate_detected", {"existing_startup_id": duplicate.startup_id})
            duplicate.review_tasks.append(
                ReviewTask(
                    level=ReviewLevel.AUTO_APPROVE,
                    reason="Duplicate candidate merged into existing startup profile.",
                    step="dedupe",
                    payload={"duplicate_of": duplicate.startup_id},
                )
            )
            return duplicate

        record = self.agents.intake.intake(sourced_candidate, startup_id)
        record.state = StartupState.CANDIDATE
        record.source_payload.setdefault("zone_a_runtime", {})
        record.source_payload["zone_a_runtime"]["agent_mode"] = self.agent_mode
        record.source_payload["zone_a_runtime"]["orchestrator"] = "hermes" if self.agent_mode == "hermes" else "heuristic"
        self.store.save_startup(record)
        self.store.emit(record.startup_id, "intake_started", {"website": record.website})

        self._apply_schema_validation(record)
        record.state = StartupState.INTAKE_COMPLETE
        self.store.emit(record.startup_id, "schema_validated", {"issues": len(record.validation_issues)})

        record = self.agents.enrichment.enrich(record)
        record.state = StartupState.ENRICHED
        self.store.emit(record.startup_id, "public_enrichment_complete", {"sector": record.sector})

        record = self.agents.validation.validate(record)
        record.state = StartupState.VALIDATED
        self.store.emit(
            record.startup_id,
            "validation_complete",
            {"confidence": record.confidence, "risk_flags": list(record.risk_flags)},
        )

        validation_gate = self._policy_gate_after_validation(record)
        if validation_gate is not None:
            record.review_tasks.append(validation_gate)
            self.store.emit(
                record.startup_id,
                "validation_policy_gate",
                {"level": validation_gate.level.value, "reason": validation_gate.reason},
            )
            if validation_gate.level == ReviewLevel.ESCALATE:
                record.state = StartupState.PARKED
                record.output_status = OutputStatus.PARKED
                record.next_action = self._decide_next_action(record)
                record.external_scoring_handoff = self._build_external_scoring_handoff(record)
                self.store.save_startup(record)
                return record
            if validation_gate.level == ReviewLevel.REVIEW:
                record.state = StartupState.NEEDS_CLARIFICATION

        record.qa_summary = self.agents.qa.review(record)
        record.state = StartupState.QA_COMPLETE
        self.store.emit(record.startup_id, "qa_complete", {"summary": record.qa_summary})

        handoff_gate = self._policy_gate_before_external_scoring(record, external_sharing_requested)
        if handoff_gate is not None:
            record.review_tasks.append(handoff_gate)
            self.store.emit(
                record.startup_id,
                "external_scoring_policy_gate",
                {"level": handoff_gate.level.value, "reason": handoff_gate.reason},
            )

        record.output_status = self._decide_output_status(record)
        record.state = StartupState(record.output_status.value)
        record.next_action = self._decide_next_action(record)
        record.external_scoring_handoff = self._build_external_scoring_handoff(record)

        feedback_draft = self.agents.founder_feedback.draft(record)
        record.founder_feedback_draft = feedback_draft
        self.store.emit(record.startup_id, "founder_feedback_drafted", {"draft": feedback_draft})
        self.store.emit(
            record.startup_id,
            "external_scoring_handoff_prepared",
            {
                "target": record.external_scoring_handoff.target if record.external_scoring_handoff else None,
                "status": record.external_scoring_handoff.status if record.external_scoring_handoff else None,
                "next_action": record.next_action,
            },
        )
        self.store.emit(record.startup_id, "output_ready", {"status": record.output_status.value})
        self.store.save_startup(record)
        return record

    def _apply_schema_validation(self, record: StartupRecord) -> None:
        required_fields = ["name", "website", "source", "stage", "sector", "business_model"]
        for field_name in required_fields:
            if not getattr(record, field_name):
                record.add_issue("missing_field", f"{field_name} is required")

    def _policy_gate_after_validation(self, record: StartupRecord) -> ReviewTask | None:
        severe_issue = any(issue.severity == "high" for issue in record.validation_issues)
        if "contradictory_claims" in record.risk_flags or "nda_sensitive" in record.risk_flags:
            return ReviewTask(
                level=ReviewLevel.ESCALATE,
                reason="Contradictory or sensitive data requires operator escalation.",
                step="validation",
            )
        if record.confidence < 0.7 or severe_issue:
            return ReviewTask(
                level=ReviewLevel.REVIEW,
                reason="Low confidence profile requires clarification or review.",
                step="validation",
            )
        return None

    def _policy_gate_before_external_scoring(
        self,
        record: StartupRecord,
        external_sharing_requested: bool,
    ) -> ReviewTask | None:
        if external_sharing_requested:
            return ReviewTask(
                level=ReviewLevel.REVIEW,
                reason="External export requires human approval before sending the startup to downstream systems.",
                step="handoff",
            )
        if record.confidence < 0.75:
            return ReviewTask(
                level=ReviewLevel.REVIEW,
                reason="Startup profile is valid internally, but confidence is below the external handoff threshold.",
                step="handoff",
            )
        return None

    def _decide_output_status(self, record: StartupRecord) -> OutputStatus:
        if any(task.level == ReviewLevel.ESCALATE for task in record.review_tasks):
            return OutputStatus.PARKED
        if record.confidence >= 0.8 and len(record.validation_issues) <= 1:
            return OutputStatus.READY_FOR_EXTERNAL_SCORING
        if record.confidence >= 0.65:
            return OutputStatus.NURTURE
        if record.confidence >= 0.5:
            return OutputStatus.RETENTION
        return OutputStatus.PARKED

    def _decide_next_action(self, record: StartupRecord) -> str:
        mapping = {
            OutputStatus.READY_FOR_EXTERNAL_SCORING: "send_to_existing_scoring_site",
            OutputStatus.NURTURE: "request_missing_data_and_retry",
            OutputStatus.RETENTION: "keep_warm_and_request_updates",
            OutputStatus.PARKED: "manual_operator_review",
        }
        status = record.output_status or OutputStatus.PARKED
        return mapping[status]

    def _build_external_scoring_handoff(self, record: StartupRecord) -> ExternalScoringHandoff:
        if record.output_status != OutputStatus.READY_FOR_EXTERNAL_SCORING:
            return ExternalScoringHandoff(
                target="existing_scoring_site",
                status="blocked",
                payload={},
                notes=[
                    "Startup is not ready for external scoring yet.",
                    f"Next action: {record.next_action}",
                ],
            )

        payload = {
            "startup_id": record.startup_id,
            "name": record.name,
            "website": record.website,
            "sector": record.sector,
            "business_model": record.business_model,
            "stage": record.stage,
            "geography": record.geography,
            "team_size": record.team_size,
            "monthly_revenue_usd": record.monthly_revenue_usd,
            "monthly_growth_pct": record.monthly_growth_pct,
            "confidence": record.confidence,
            "risk_flags": record.risk_flags,
            "validation_issues": [
                {"code": issue.code, "message": issue.message, "severity": issue.severity}
                for issue in record.validation_issues
            ],
        }
        return ExternalScoringHandoff(
            target="existing_scoring_site",
            status="ready",
            payload=payload,
            notes=[
                "Zone A completed sourcing, intake, enrichment, validation, QA, and founder feedback.",
                "Scoring is delegated to the existing external scoring product.",
            ],
        )

    def _make_startup_id(self, website: str, startup_name: str) -> str:
        digest = sha1(f"{website}|{startup_name}".encode("utf-8")).hexdigest()
        return f"startup_{digest[:12]}"
