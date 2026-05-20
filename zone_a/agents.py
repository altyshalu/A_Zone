"""Bounded agent interfaces plus heuristic and Hermes-backed implementations."""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any, Protocol
from urllib import error, request

from .integrations import StartupWebResearchService
from .models import SourceDocument, StartupCandidate, StartupRecord
from .settings import (
    ENABLE_WEB_RESEARCH,
    EXA_API_KEY,
    FIRECRAWL_API_KEY,
    GITHUB_PERSONAL_ACCESS_TOKEN,
    HERMES_API_BASE,
    HERMES_API_KEY,
    HERMES_MODEL,
    HERMES_TIMEOUT_SECONDS,
    PARALLEL_API_KEY,
    hermes_is_configured,
)


class SourcingAgent(Protocol):
    def source(self, candidate: StartupCandidate) -> StartupCandidate:
        """Normalize a raw candidate before deterministic gates."""


class IntakeAgent(Protocol):
    def intake(self, candidate: StartupCandidate, startup_id: str) -> StartupRecord:
        """Parse raw form, deck, or email into a structured startup record."""


class PublicEnrichmentAgent(Protocol):
    def enrich(self, record: StartupRecord) -> StartupRecord:
        """Cross-check and enrich public information."""


class ValidationAgent(Protocol):
    def validate(self, record: StartupRecord) -> StartupRecord:
        """Assign confidence, contradictions, and clarification requests."""


class QAAgent(Protocol):
    def review(self, record: StartupRecord) -> str:
        """Produce a trust summary for the generated record."""


class FounderFeedbackAgent(Protocol):
    def draft(self, record: StartupRecord) -> str:
        """Draft feedback or retention messaging for founders."""


@dataclass(slots=True)
class ZoneAAgentSuite:
    sourcing: SourcingAgent
    intake: IntakeAgent
    enrichment: PublicEnrichmentAgent
    validation: ValidationAgent
    qa: QAAgent
    founder_feedback: FounderFeedbackAgent


@dataclass(slots=True)
class HermesChatClient:
    api_base: str
    api_key: str
    model: str
    timeout_seconds: int = 45

    def complete_json(self, system_prompt: str, user_payload: dict[str, Any]) -> dict[str, Any]:
        payload = {
            "model": self.model,
            "temperature": 0.2,
            "response_format": {"type": "json_object"},
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": json.dumps(user_payload, ensure_ascii=False)},
            ],
        }
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        endpoint = self.api_base.rstrip("/") + "/chat/completions"
        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }
        req = request.Request(endpoint, data=body, headers=headers, method="POST")
        try:
            with request.urlopen(req, timeout=self.timeout_seconds) as response:
                raw = json.loads(response.read().decode("utf-8"))
        except error.URLError as exc:
            raise RuntimeError(f"Hermes request failed: {exc}") from exc

        choices = raw.get("choices", [])
        if not choices:
            raise RuntimeError("Hermes response did not include choices.")
        content = choices[0].get("message", {}).get("content", "")
        if not content:
            raise RuntimeError("Hermes response content was empty.")
        try:
            return json.loads(content)
        except json.JSONDecodeError as exc:
            raise RuntimeError(f"Hermes returned non-JSON content: {content}") from exc


class HeuristicSourcingAgent:
    def source(self, candidate: StartupCandidate) -> StartupCandidate:
        normalized_website = candidate.website.strip().lower().removesuffix("/")
        return StartupCandidate(
            source=candidate.source.strip().lower(),
            startup_name=candidate.startup_name.strip(),
            website=normalized_website,
            founder_email=candidate.founder_email,
            deck_text=candidate.deck_text,
            notes=candidate.notes,
            metadata=dict(candidate.metadata),
        )


class HeuristicIntakeAgent:
    def intake(self, candidate: StartupCandidate, startup_id: str) -> StartupRecord:
        deck_text = candidate.deck_text or ""
        metadata = dict(candidate.metadata)
        sector = metadata.get("sector") or _extract_keyword(deck_text, ["ai", "fintech", "health", "devtools", "saas"])
        stage = metadata.get("stage") or _infer_stage(deck_text)
        business_model = metadata.get("business_model") or _extract_keyword(deck_text, ["b2b", "b2c", "marketplace", "enterprise"])
        return StartupRecord(
            startup_id=startup_id,
            name=candidate.startup_name,
            website=candidate.website,
            source=candidate.source,
            founder_email=candidate.founder_email,
            deck_text=deck_text,
            stage=stage,
            sector=sector,
            business_model=business_model,
            geography=metadata.get("geography", "unknown"),
            team_size=metadata.get("team_size"),
            monthly_revenue_usd=metadata.get("monthly_revenue_usd"),
            monthly_growth_pct=metadata.get("monthly_growth_pct"),
            funding_stage=metadata.get("funding_stage", stage),
            documents=[
                SourceDocument(
                    kind="deck_text" if deck_text else "source_notes",
                    title=f"{candidate.startup_name} primary intake",
                    content=deck_text or candidate.notes or "",
                    source_url=candidate.website,
                )
            ],
            source_payload=metadata,
        )


class HeuristicPublicEnrichmentAgent:
    def __init__(self, web_research: StartupWebResearchService | None = None) -> None:
        self.web_research = web_research

    def enrich(self, record: StartupRecord) -> StartupRecord:
        text = f"{record.deck_text or ''} {record.website} {record.name}".lower()
        if record.sector is None:
            record.sector = _extract_keyword(text, ["ai", "fintech", "health", "devtools", "saas"])
        if record.geography == "unknown":
            record.geography = _extract_keyword(text, ["us", "uk", "europe", "mena", "central asia"]) or "unknown"
        if record.team_size is None and "team of" in text:
            record.team_size = _extract_first_int_after_phrase(text, "team of")
        if self.web_research is not None:
            record = self.web_research.enrich_record(record)
        return record


class HeuristicValidationAgent:
    def validate(self, record: StartupRecord) -> StartupRecord:
        score = 1.0

        required_fields = {
            "stage": record.stage,
            "sector": record.sector,
            "business_model": record.business_model,
            "website": record.website,
        }
        for field_name, value in required_fields.items():
            if not value:
                record.add_issue("missing_field", f"Missing required field: {field_name}", severity="medium")
                score -= 0.15

        if record.monthly_growth_pct is not None and record.monthly_growth_pct > 300:
            record.risk_flags.append("suspicious_growth")
            record.add_issue("suspicious_metric", "Monthly growth exceeds 300%", severity="high")
            score -= 0.35

        if record.monthly_revenue_usd is not None and record.monthly_revenue_usd < 0:
            record.risk_flags.append("invalid_revenue")
            record.add_issue("invalid_metric", "Revenue cannot be negative", severity="high")
            score -= 0.5

        if record.deck_text and "nda" in record.deck_text.lower():
            record.risk_flags.append("nda_sensitive")
            record.add_issue("sensitive_profile", "Deck mentions NDA or confidentiality", severity="high")
            score -= 0.2

        if record.deck_text and "contradiction" in record.deck_text.lower():
            record.risk_flags.append("contradictory_claims")
            record.add_issue("contradiction", "Conflicting claims detected in source material", severity="high")
            score -= 0.4

        record.confidence = max(0.0, min(1.0, score))
        return record


class HeuristicQAAgent:
    def review(self, record: StartupRecord) -> str:
        if "contradictory_claims" in record.risk_flags:
            return "QA flagged contradictions and recommends escalation."
        if record.confidence < 0.7:
            return "QA recommends human review due to low confidence."
        return "QA passed. Startup asset is ready for downstream external scoring."


class HeuristicFounderFeedbackAgent:
    def draft(self, record: StartupRecord) -> str:
        if record.output_status is None:
            return "No feedback available before output status is assigned."
        if record.output_status == record.output_status.READY_FOR_EXTERNAL_SCORING:
            return (
                f"Thanks for submitting {record.name}. Your profile is validated and now ready "
                "for external scoring."
            )
        if record.output_status == record.output_status.NURTURE:
            return (
                f"{record.name} looks promising. We need a few more updates on traction and metrics "
                "before external scoring."
            )
        if record.output_status == record.output_status.RETENTION:
            return (
                f"We would like to keep {record.name} warm in the pipeline. Please share fresh "
                "metrics or milestones when available."
            )
        return (
            f"{record.name} is currently parked because the available information is incomplete or "
            "too risky for automated progression."
        )


class HermesSourcingAgent:
    def __init__(self, client: HermesChatClient, fallback: SourcingAgent) -> None:
        self.client = client
        self.fallback = fallback

    def source(self, candidate: StartupCandidate) -> StartupCandidate:
        default = self.fallback.source(candidate)
        prompt = (
            "You are Hermes Zone A Sourcing Agent. Normalize startup lead data conservatively. "
            "Return JSON with keys: source, startup_name, website, founder_email, deck_text, notes, metadata."
        )
        try:
            result = self.client.complete_json(
                prompt,
                {
                    "candidate": {
                        "source": candidate.source,
                        "startup_name": candidate.startup_name,
                        "website": candidate.website,
                        "founder_email": candidate.founder_email,
                        "deck_text": candidate.deck_text,
                        "notes": candidate.notes,
                        "metadata": candidate.metadata,
                    },
                    "rules": [
                        "Lowercase and trim website.",
                        "Do not invent metrics.",
                        "Preserve supplied metadata unless normalization is obvious.",
                    ],
                    "fallback": {
                        "source": default.source,
                        "startup_name": default.startup_name,
                        "website": default.website,
                        "founder_email": default.founder_email,
                        "deck_text": default.deck_text,
                        "notes": default.notes,
                        "metadata": default.metadata,
                    },
                },
            )
            return StartupCandidate(
                source=str(result.get("source", default.source)),
                startup_name=str(result.get("startup_name", default.startup_name)),
                website=str(result.get("website", default.website)),
                founder_email=_or_none(result.get("founder_email"), default.founder_email),
                deck_text=_or_none(result.get("deck_text"), default.deck_text),
                notes=_or_none(result.get("notes"), default.notes),
                metadata=_dict_or_default(result.get("metadata"), default.metadata),
            )
        except Exception:
            return default


class HermesIntakeAgent:
    def __init__(self, client: HermesChatClient, fallback: IntakeAgent) -> None:
        self.client = client
        self.fallback = fallback

    def intake(self, candidate: StartupCandidate, startup_id: str) -> StartupRecord:
        default = self.fallback.intake(candidate, startup_id)
        prompt = (
            "You are Hermes Zone A Intake Agent. Convert the lead into a structured startup record. "
            "Return JSON with keys: name, website, source, founder_email, deck_text, business_model, stage, "
            "geography, sector, team_size, monthly_revenue_usd, monthly_growth_pct, funding_stage, "
            "documents, source_payload."
        )
        try:
            result = self.client.complete_json(
                prompt,
                {
                    "candidate": {
                        "source": candidate.source,
                        "startup_name": candidate.startup_name,
                        "website": candidate.website,
                        "founder_email": candidate.founder_email,
                        "deck_text": candidate.deck_text,
                        "notes": candidate.notes,
                        "metadata": candidate.metadata,
                    },
                    "fallback_record": default.to_dict(),
                    "rules": [
                        "Use null when unknown.",
                        "Do not invent traction metrics.",
                        "Documents should be a list of objects with kind, title, content, source_url.",
                    ],
                },
            )
            documents = _documents_or_default(result.get("documents"), default.documents)
            return StartupRecord(
                startup_id=startup_id,
                name=str(result.get("name", default.name)),
                website=str(result.get("website", default.website)),
                source=str(result.get("source", default.source)),
                founder_email=_or_none(result.get("founder_email"), default.founder_email),
                deck_text=_or_none(result.get("deck_text"), default.deck_text),
                business_model=_or_none(result.get("business_model"), default.business_model),
                stage=_or_none(result.get("stage"), default.stage),
                geography=_or_none(result.get("geography"), default.geography),
                sector=_or_none(result.get("sector"), default.sector),
                team_size=_int_or_none(result.get("team_size"), default.team_size),
                monthly_revenue_usd=_int_or_none(result.get("monthly_revenue_usd"), default.monthly_revenue_usd),
                monthly_growth_pct=_int_or_none(result.get("monthly_growth_pct"), default.monthly_growth_pct),
                funding_stage=_or_none(result.get("funding_stage"), default.funding_stage),
                documents=documents,
                source_payload=_dict_or_default(result.get("source_payload"), default.source_payload),
            )
        except Exception:
            return default


class HermesPublicEnrichmentAgent:
    def __init__(
        self,
        client: HermesChatClient,
        fallback: PublicEnrichmentAgent,
    ) -> None:
        self.client = client
        self.fallback = fallback

    def enrich(self, record: StartupRecord) -> StartupRecord:
        default = self.fallback.enrich(record)
        prompt = (
            "You are Hermes Zone A Enrichment Agent. Improve the startup record conservatively from the provided "
            "material only. Return JSON with keys: sector, geography, team_size, business_model, stage, "
            "monthly_revenue_usd, monthly_growth_pct, documents_to_append."
        )
        try:
            result = self.client.complete_json(
                prompt,
                {
                    "record": default.to_dict(),
                    "rules": [
                        "Use only information present in the record or deck text.",
                        "If unsure, keep the original value.",
                        "documents_to_append should be a list of SourceDocument objects.",
                    ],
                },
            )
            default.sector = _or_none(result.get("sector"), default.sector)
            default.geography = _or_none(result.get("geography"), default.geography)
            default.team_size = _int_or_none(result.get("team_size"), default.team_size)
            default.business_model = _or_none(result.get("business_model"), default.business_model)
            default.stage = _or_none(result.get("stage"), default.stage)
            default.monthly_revenue_usd = _int_or_none(result.get("monthly_revenue_usd"), default.monthly_revenue_usd)
            default.monthly_growth_pct = _int_or_none(result.get("monthly_growth_pct"), default.monthly_growth_pct)
            default.documents.extend(_documents_or_default(result.get("documents_to_append"), []))
            return default
        except Exception:
            return default


class HermesValidationAgent:
    def __init__(self, client: HermesChatClient, fallback: ValidationAgent) -> None:
        self.client = client
        self.fallback = fallback

    def validate(self, record: StartupRecord) -> StartupRecord:
        default = self.fallback.validate(record)
        prompt = (
            "You are Hermes Zone A Validation Agent. Review the startup record and return JSON with keys: "
            "confidence, risk_flags, validation_issues. validation_issues must be objects with code, message, severity."
        )
        try:
            result = self.client.complete_json(
                prompt,
                {
                    "record": default.to_dict(),
                    "rules": [
                        "Confidence must be a float between 0 and 1.",
                        "Keep risk_flags short and machine-readable.",
                        "Use severity values low, medium, or high.",
                    ],
                },
            )
            default.confidence = _float_or_default(result.get("confidence"), default.confidence)
            default.risk_flags = _string_list_or_default(result.get("risk_flags"), default.risk_flags)
            default.validation_issues = []
            for issue in result.get("validation_issues", []):
                if isinstance(issue, dict) and issue.get("code") and issue.get("message"):
                    default.add_issue(
                        str(issue["code"]),
                        str(issue["message"]),
                        severity=str(issue.get("severity", "medium")),
                    )
            return default
        except Exception:
            return default


class HermesQAAgent:
    def __init__(self, client: HermesChatClient, fallback: QAAgent) -> None:
        self.client = client
        self.fallback = fallback

    def review(self, record: StartupRecord) -> str:
        default = self.fallback.review(record)
        prompt = (
            "You are Hermes Zone A QA Agent. Return JSON with a single key `summary` that explains whether "
            "the startup asset is trustworthy enough to proceed to downstream scoring."
        )
        try:
            result = self.client.complete_json(prompt, {"record": record.to_dict(), "fallback_summary": default})
            return str(result.get("summary", default))
        except Exception:
            return default


class HermesFounderFeedbackAgent:
    def __init__(self, client: HermesChatClient, fallback: FounderFeedbackAgent) -> None:
        self.client = client
        self.fallback = fallback

    def draft(self, record: StartupRecord) -> str:
        default = self.fallback.draft(record)
        prompt = (
            "You are Hermes Zone A Founder Feedback Agent. Return JSON with a single key `draft` containing "
            "a concise founder-facing update based on the current startup status."
        )
        try:
            result = self.client.complete_json(prompt, {"record": record.to_dict(), "fallback_draft": default})
            return str(result.get("draft", default))
        except Exception:
            return default


def default_agent_suite() -> ZoneAAgentSuite:
    web_research = _make_web_research_service() if ENABLE_WEB_RESEARCH else None
    return ZoneAAgentSuite(
        sourcing=HeuristicSourcingAgent(),
        intake=HeuristicIntakeAgent(),
        enrichment=HeuristicPublicEnrichmentAgent(web_research=web_research),
        validation=HeuristicValidationAgent(),
        qa=HeuristicQAAgent(),
        founder_feedback=HeuristicFounderFeedbackAgent(),
    )


def hermes_agent_suite() -> ZoneAAgentSuite:
    heuristic = default_agent_suite()
    if not hermes_is_configured():
        return heuristic
    client = HermesChatClient(
        api_base=HERMES_API_BASE,
        api_key=HERMES_API_KEY,
        model=HERMES_MODEL,
        timeout_seconds=HERMES_TIMEOUT_SECONDS,
    )
    return ZoneAAgentSuite(
        sourcing=HermesSourcingAgent(client, heuristic.sourcing),
        intake=HermesIntakeAgent(client, heuristic.intake),
        enrichment=HermesPublicEnrichmentAgent(client, heuristic.enrichment),
        validation=HermesValidationAgent(client, heuristic.validation),
        qa=HermesQAAgent(client, heuristic.qa),
        founder_feedback=HermesFounderFeedbackAgent(client, heuristic.founder_feedback),
    )


def resolve_agent_suite(mode: str | None) -> ZoneAAgentSuite:
    if (mode or "").strip().lower() == "hermes":
        return hermes_agent_suite()
    return default_agent_suite()


def _make_web_research_service() -> StartupWebResearchService | None:
    service = StartupWebResearchService(
        exa_api_key=EXA_API_KEY,
        firecrawl_api_key=FIRECRAWL_API_KEY,
        parallel_api_key=PARALLEL_API_KEY,
        github_token=GITHUB_PERSONAL_ACCESS_TOKEN,
    )
    return service if service.is_configured() else None


def _extract_keyword(text: str, options: list[str]) -> str | None:
    haystack = text.lower()
    for option in options:
        if option in haystack:
            return option
    return None


def _extract_first_int_after_phrase(text: str, phrase: str) -> int | None:
    start = text.find(phrase)
    if start == -1:
        return None
    suffix = text[start + len(phrase):]
    digits = []
    for char in suffix:
        if char.isdigit():
            digits.append(char)
        elif digits:
            break
    return int("".join(digits)) if digits else None


def _infer_stage(deck_text: str) -> str:
    text = deck_text.lower()
    if "series a" in text:
        return "series_a"
    if "seed" in text:
        return "seed"
    if "pre-seed" in text:
        return "pre-seed"
    return "pre-seed"


def _or_none(value: Any, default: Any) -> Any:
    if value in ("", None):
        return default
    return value


def _int_or_none(value: Any, default: int | None) -> int | None:
    if value in ("", None):
        return default
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _float_or_default(value: Any, default: float) -> float:
    try:
        parsed = float(value)
    except (TypeError, ValueError):
        return default
    return max(0.0, min(1.0, parsed))


def _dict_or_default(value: Any, default: dict[str, Any]) -> dict[str, Any]:
    if isinstance(value, dict):
        return value
    return dict(default)


def _string_list_or_default(value: Any, default: list[str]) -> list[str]:
    if not isinstance(value, list):
        return list(default)
    return [str(item) for item in value if item not in ("", None)]


def _documents_or_default(value: Any, default: list[SourceDocument]) -> list[SourceDocument]:
    if not isinstance(value, list):
        return list(default)
    documents: list[SourceDocument] = []
    for item in value:
        if not isinstance(item, dict):
            continue
        if not item.get("kind") or not item.get("title"):
            continue
        documents.append(
            SourceDocument(
                kind=str(item["kind"]),
                title=str(item["title"]),
                content=str(item.get("content", "")),
                source_url=_or_none(item.get("source_url"), None),
            )
        )
    return documents or list(default)
