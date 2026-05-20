"""Domain models for Zone A."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from enum import Enum
from typing import Any


class StartupState(str, Enum):
    NEW = "new"
    CANDIDATE = "candidate"
    INTAKE_COMPLETE = "intake_complete"
    ENRICHED = "enriched"
    VALIDATED = "validated"
    NEEDS_CLARIFICATION = "needs_clarification"
    QA_COMPLETE = "qa_complete"
    READY_FOR_EXTERNAL_SCORING = "ready_for_external_scoring"
    NURTURE = "nurture"
    RETENTION = "retention"
    PARKED = "parked"


class ReviewLevel(str, Enum):
    AUTO_APPROVE = "auto_approve"
    REVIEW = "review"
    ESCALATE = "escalate"


class OutputStatus(str, Enum):
    READY_FOR_EXTERNAL_SCORING = "ready_for_external_scoring"
    NURTURE = "nurture"
    RETENTION = "retention"
    PARKED = "parked"


@dataclass(slots=True)
class StartupCandidate:
    """Raw signal before intake normalization."""

    source: str
    startup_name: str
    website: str
    founder_email: str | None = None
    deck_text: str | None = None
    notes: str | None = None
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass(slots=True)
class ValidationIssue:
    code: str
    message: str
    severity: str = "medium"


@dataclass(slots=True)
class ReviewTask:
    level: ReviewLevel
    reason: str
    step: str
    payload: dict[str, Any] = field(default_factory=dict)


@dataclass(slots=True)
class EventRecord:
    startup_id: str
    event_type: str
    detail: dict[str, Any]


@dataclass(slots=True)
class SourceDocument:
    kind: str
    title: str
    content: str
    source_url: str | None = None


@dataclass(slots=True)
class ExternalScoringHandoff:
    target: str
    status: str
    payload: dict[str, Any] = field(default_factory=dict)
    notes: list[str] = field(default_factory=list)


@dataclass(slots=True)
class StartupRecord:
    startup_id: str
    name: str
    website: str
    source: str
    state: StartupState = StartupState.NEW
    founder_email: str | None = None
    deck_text: str | None = None
    business_model: str | None = None
    stage: str | None = None
    geography: str | None = None
    sector: str | None = None
    team_size: int | None = None
    monthly_revenue_usd: int | None = None
    monthly_growth_pct: int | None = None
    funding_stage: str | None = None
    confidence: float = 0.0
    risk_flags: list[str] = field(default_factory=list)
    validation_issues: list[ValidationIssue] = field(default_factory=list)
    qa_summary: str | None = None
    founder_feedback_draft: str | None = None
    next_action: str | None = None
    external_scoring_handoff: ExternalScoringHandoff | None = None
    output_status: OutputStatus | None = None
    review_tasks: list[ReviewTask] = field(default_factory=list)
    documents: list[SourceDocument] = field(default_factory=list)
    source_payload: dict[str, Any] = field(default_factory=dict)

    def add_issue(self, code: str, message: str, severity: str = "medium") -> None:
        self.validation_issues.append(ValidationIssue(code=code, message=message, severity=severity))

    def to_dict(self) -> dict[str, Any]:
        payload = asdict(self)
        payload["state"] = self.state.value
        payload["output_status"] = self.output_status.value if self.output_status else None
        return payload

    @classmethod
    def from_dict(cls, payload: dict[str, Any]) -> "StartupRecord":
        validation_issues_data = payload.get("validation_issues", [])
        review_tasks_data = payload.get("review_tasks", [])
        documents_data = payload.get("documents", [])
        handoff_data = payload.get("external_scoring_handoff")

        state_value = _normalize_legacy_state(payload.get("state", StartupState.NEW.value))
        output_status_value = _normalize_legacy_output_status(payload.get("output_status"))

        return cls(
            startup_id=payload["startup_id"],
            name=payload["name"],
            website=payload["website"],
            source=payload["source"],
            state=StartupState(state_value),
            founder_email=payload.get("founder_email"),
            deck_text=payload.get("deck_text"),
            business_model=payload.get("business_model"),
            stage=payload.get("stage"),
            geography=payload.get("geography"),
            sector=payload.get("sector"),
            team_size=payload.get("team_size"),
            monthly_revenue_usd=payload.get("monthly_revenue_usd"),
            monthly_growth_pct=payload.get("monthly_growth_pct"),
            funding_stage=payload.get("funding_stage"),
            confidence=payload.get("confidence", 0.0),
            risk_flags=list(payload.get("risk_flags", [])),
            validation_issues=[ValidationIssue(**issue) for issue in validation_issues_data],
            qa_summary=payload.get("qa_summary"),
            founder_feedback_draft=payload.get("founder_feedback_draft"),
            next_action=payload.get("next_action"),
            external_scoring_handoff=ExternalScoringHandoff(**handoff_data) if handoff_data else None,
            output_status=OutputStatus(output_status_value) if output_status_value else None,
            review_tasks=[
                ReviewTask(
                    level=ReviewLevel(task["level"]),
                    reason=task["reason"],
                    step=task["step"],
                    payload=task.get("payload", {}),
                )
                for task in review_tasks_data
            ],
            documents=[SourceDocument(**document) for document in documents_data],
            source_payload=dict(payload.get("source_payload", {})),
        )


def _normalize_legacy_state(value: str) -> str:
    mapping = {
        "ready_for_zone_b": StartupState.READY_FOR_EXTERNAL_SCORING.value,
        "scored_internal": StartupState.READY_FOR_EXTERNAL_SCORING.value,
        "awaiting_review": StartupState.NEEDS_CLARIFICATION.value,
    }
    return mapping.get(value, value)


def _normalize_legacy_output_status(value: str | None) -> str | None:
    if value is None:
        return None
    mapping = {
        "ready_for_zone_b": OutputStatus.READY_FOR_EXTERNAL_SCORING.value,
    }
    return mapping.get(value, value)
