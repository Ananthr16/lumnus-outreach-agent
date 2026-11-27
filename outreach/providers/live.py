"""Placeholders for the real providers. Nothing here runs yet: the first build is free mock scaffolding.

To make one live, implement the matching Protocol from base.py and wire it in providers/__init__.py.
Keep each provider's rate and credit limits here, next to the code that spends them.
"""

from __future__ import annotations

from typing import Any

from .base import CompanyCandidate, Evidence, FoundContact, LLMResult

_NOT_YET = "Live providers are not built yet. Set OUTREACH_PROVIDERS=mock."


class TavilySearch:
    """Tavily search API. 1,000 free credits a month. Needs TAVILY_API_KEY."""

    async def resolve_company(self, name: str) -> list[CompanyCandidate]:
        raise NotImplementedError(_NOT_YET)

    async def search(self, company: str, domain: str, query: str) -> list[Evidence]:
        raise NotImplementedError(_NOT_YET)


class PublicJobBoards:
    """Greenhouse boards-api (GET /v1/boards/{token}/jobs) and Lever (GET /v0/postings/{site}?mode=json). No auth."""

    async def list_jobs(self, company: str, domain: str) -> list[Evidence]:
        raise NotImplementedError(_NOT_YET)


class EdgarFilings:
    """SEC EDGAR full-text and submissions APIs. Free; send a contact User-Agent; max 10 requests/second."""

    async def recent_filings(self, company: str, domain: str) -> list[Evidence]:
        raise NotImplementedError(_NOT_YET)


class HunterContacts:
    """Hunter domain search + email verifier. Free plan: 50 credits/month shared by find and verify.
    Ration it: only look up the contact for a claimed team, and allow manual entry instead."""

    async def find_contact(self, domain: str, team_name: str, function: str | None) -> FoundContact | None:
        raise NotImplementedError(_NOT_YET)


class ClaudeLLM:
    """Anthropic Messages API. Haiku 5.5 for extraction (discover_teams), Sonnet 5.5 for propose_project
    and draft_email. Needs ANTHROPIC_API_KEY. Record usage.input_tokens / output_tokens in LLMResult."""

    async def complete_json(self, task: str, prompt: str, *, model: str, context: dict[str, Any]) -> LLMResult:
        raise NotImplementedError(_NOT_YET)


class GmailDrafts:
    """Gmail API users.drafts.create with the gmail.compose scope. Creates a draft only; a person presses Send."""

    async def create_draft(self, to: str, subject: str, body: str) -> str:
        raise NotImplementedError(_NOT_YET)
