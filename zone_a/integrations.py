"""External web integrations for Zone A startup sourcing and enrichment."""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any
from urllib import error, parse, request

from .models import SourceDocument, StartupRecord


@dataclass(slots=True)
class SearchFinding:
    provider: str
    source: str
    title: str
    url: str
    snippet: str


class StartupWebResearchService:
    """Collect startup evidence from public web sources through search providers."""

    SITE_DOMAINS: dict[str, list[str] | None] = {
        "company_website": None,
        "crunchbase": ["crunchbase.com"],
        "linkedin": ["linkedin.com"],
        "product_hunt": ["producthunt.com"],
        "wellfound": ["wellfound.com", "angel.co"],
        "y_combinator": ["ycombinator.com"],
        "github": ["github.com"],
        "news": None,
    }

    def __init__(
        self,
        exa_api_key: str = "",
        firecrawl_api_key: str = "",
        parallel_api_key: str = "",
        github_token: str = "",
        timeout_seconds: int = 20,
    ) -> None:
        self.exa_api_key = exa_api_key
        self.firecrawl_api_key = firecrawl_api_key
        self.parallel_api_key = parallel_api_key
        self.github_token = github_token
        self.timeout_seconds = timeout_seconds

    def is_configured(self) -> bool:
        return bool(self.exa_api_key or self.firecrawl_api_key or self.parallel_api_key or self.github_token)

    def enrich_record(self, record: StartupRecord) -> StartupRecord:
        if not self.is_configured():
            return record

        findings: list[SearchFinding] = []
        for source_name in self.SITE_DOMAINS:
            query = self._build_query(record, source_name)
            findings.extend(self._search(query, source_name))

        if not findings:
            return record

        self._apply_findings(record, findings)
        return record

    def _build_query(self, record: StartupRecord, source_name: str) -> str:
        website_host = parse.urlparse(record.website).netloc.replace("www.", "")
        company_name = record.name
        if source_name == "company_website":
            return f"{company_name} {website_host}"
        if source_name == "news":
            return f"{company_name} startup funding product launch news"
        return f"{company_name} {website_host} {source_name.replace('_', ' ')}"

    def _search(self, query: str, source_name: str) -> list[SearchFinding]:
        include_domains = self.SITE_DOMAINS[source_name]
        results: list[SearchFinding] = []
        results.extend(self._search_exa(query, source_name, include_domains))
        results.extend(self._search_firecrawl(query, source_name, include_domains))
        results.extend(self._search_parallel(query, source_name))
        if source_name == "github":
            results.extend(self._search_github(query))
        return self._dedupe(results)

    def _search_exa(self, query: str, source_name: str, include_domains: list[str] | None) -> list[SearchFinding]:
        if not self.exa_api_key:
            return []
        payload: dict[str, Any] = {"query": query, "numResults": 3, "text": True}
        if include_domains:
            payload["includeDomains"] = include_domains
        raw = self._post_json(
            "https://api.exa.ai/search",
            payload,
            {"x-api-key": self.exa_api_key, "Content-Type": "application/json"},
        )
        findings: list[SearchFinding] = []
        for item in raw.get("results", []):
            findings.append(
                SearchFinding(
                    provider="exa",
                    source=source_name,
                    title=str(item.get("title", "")),
                    url=str(item.get("url", "")),
                    snippet=_clean_snippet(item.get("text") or item.get("highlights") or ""),
                )
            )
        return findings

    def _search_firecrawl(
        self,
        query: str,
        source_name: str,
        include_domains: list[str] | None,
    ) -> list[SearchFinding]:
        if not self.firecrawl_api_key:
            return []
        payload: dict[str, Any] = {
            "query": query,
            "limit": 3,
            "sources": ["news"] if source_name == "news" else ["web"],
            "scrapeOptions": {"formats": ["markdown"]},
        }
        if include_domains:
            payload["includeDomains"] = include_domains
        raw = self._post_json(
            "https://api.firecrawl.dev/v2/search",
            payload,
            {"Authorization": f"Bearer {self.firecrawl_api_key}", "Content-Type": "application/json"},
        )
        findings: list[SearchFinding] = []
        for item in raw.get("data", {}).get("web", []) + raw.get("data", {}).get("news", []):
            findings.append(
                SearchFinding(
                    provider="firecrawl",
                    source=source_name,
                    title=str(item.get("title", "")),
                    url=str(item.get("url", "")),
                    snippet=_clean_snippet(item.get("markdown") or item.get("description") or item.get("snippet") or ""),
                )
            )
        return findings

    def _search_parallel(self, query: str, source_name: str) -> list[SearchFinding]:
        if not self.parallel_api_key:
            return []
        raw = self._post_json(
            "https://api.parallel.ai/v1beta/search",
            {
                "search_queries": [query],
                "objective": f"Find authoritative public startup information for {source_name}.",
                "max_chars_total": 2500,
            },
            {"x-api-key": self.parallel_api_key, "Content-Type": "application/json"},
        )
        findings: list[SearchFinding] = []
        for item in raw.get("results", []):
            findings.append(
                SearchFinding(
                    provider="parallel",
                    source=source_name,
                    title=str(item.get("title", "")),
                    url=str(item.get("url", "")),
                    snippet=_clean_snippet(" ".join(item.get("excerpts", []))),
                )
            )
        return findings

    def _search_github(self, query: str) -> list[SearchFinding]:
        if not self.github_token:
            return []
        encoded_query = parse.quote(query)
        url = f"https://api.github.com/search/repositories?q={encoded_query}&per_page=3"
        raw = self._get_json(url, {"Authorization": f"Bearer {self.github_token}", "Accept": "application/vnd.github+json"})
        findings: list[SearchFinding] = []
        for item in raw.get("items", []):
            findings.append(
                SearchFinding(
                    provider="github",
                    source="github",
                    title=str(item.get("full_name", "")),
                    url=str(item.get("html_url", "")),
                    snippet=_clean_snippet(item.get("description") or ""),
                )
            )
        return findings

    def _apply_findings(self, record: StartupRecord, findings: list[SearchFinding]) -> None:
        web_research = record.source_payload.setdefault("web_research", {})
        web_research["enabled"] = True
        web_research["providers"] = sorted({finding.provider for finding in findings})
        web_research["sources"] = sorted({finding.source for finding in findings})
        web_research["results"] = [
            {
                "provider": finding.provider,
                "source": finding.source,
                "title": finding.title,
                "url": finding.url,
                "snippet": finding.snippet,
            }
            for finding in findings
        ]

        existing_urls = {document.source_url for document in record.documents if document.source_url}
        for finding in findings:
            if not finding.url or finding.url in existing_urls:
                continue
            record.documents.append(
                SourceDocument(
                    kind=f"web_research:{finding.source}",
                    title=finding.title or finding.source,
                    content=finding.snippet,
                    source_url=finding.url,
                )
            )
            existing_urls.add(finding.url)

        text_blob = " ".join(finding.snippet.lower() for finding in findings)
        if record.sector is None:
            for sector in ["ai", "fintech", "health", "devtools", "saas", "climate", "edtech"]:
                if sector in text_blob:
                    record.sector = sector
                    break

    def _post_json(self, url: str, payload: dict[str, Any], headers: dict[str, str]) -> dict[str, Any]:
        req = request.Request(
            url,
            data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
            headers=headers,
            method="POST",
        )
        try:
            with request.urlopen(req, timeout=self.timeout_seconds) as response:
                return json.loads(response.read().decode("utf-8"))
        except (error.URLError, json.JSONDecodeError):
            return {}

    def _get_json(self, url: str, headers: dict[str, str]) -> dict[str, Any]:
        req = request.Request(url, headers=headers, method="GET")
        try:
            with request.urlopen(req, timeout=self.timeout_seconds) as response:
                return json.loads(response.read().decode("utf-8"))
        except (error.URLError, json.JSONDecodeError):
            return {}

    def _dedupe(self, findings: list[SearchFinding]) -> list[SearchFinding]:
        seen: set[tuple[str, str]] = set()
        deduped: list[SearchFinding] = []
        for finding in findings:
            key = (finding.provider, finding.url)
            if not finding.url or key in seen:
                continue
            seen.add(key)
            deduped.append(finding)
        return deduped


def _clean_snippet(value: Any) -> str:
    if isinstance(value, list):
        value = " ".join(str(item) for item in value)
    text = str(value or "").strip()
    return text[:1500]
