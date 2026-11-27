"""Provider interfaces. The pipeline only talks to these, so a real provider drops in by
implementing the same methods (see providers/live.py for where each one goes).

    Interface         Mock (now)                 Live (later)
    ---------------   ------------------------   -------------------------------------------
    SearchProvider    fixtures + generated       Tavily search (1,000 free credits / month)
    JobBoardProvider  fixtures + generated       Greenhouse boards-api, Lever v0 postings
    FilingsProvider   fixtures                   SEC EDGAR (free, User-Agent, 10 req/s)
    ContactProvider   fixtures                   Hunter find + verify (50 free credits / month)
    LLMProvider       template text              Claude Haiku 5.5 (extract), Sonnet 5.5 (draft)
    MailProvider      in-memory "draft id"       Gmail API drafts.create (a person presses Send)
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Protocol


@dataclass
class CompanyCandidate:
    name: str
    domain: str
    description: str = ""


@dataclass
class Evidence:
    kind: str  # job_post | filing | press | blog | search
    url: str
    title: str
    quote: str
    published_at: str | None = None
    team_hint: str | None = None  # e.g. the job post's department


@dataclass
class FoundContact:
    name: str
    title: str
    email: str | None
    verified: bool
    region: str | None = None
    seniority: str | None = None


@dataclass
class LLMResult:
    data: dict[str, Any]
    model: str
    tokens_in: int = 0
    tokens_out: int = 0
    cost_usd: float = 0.0


@dataclass
class ProviderUsage:
    search_credits: int = 0
    contact_credits: int = 0
    notes: list[str] = field(default_factory=list)


class SearchProvider(Protocol):
    async def resolve_company(self, name: str) -> list[CompanyCandidate]:
        """Name -> possible companies with their web domains. Several results means the name is ambiguous."""

    async def search(self, company: str, domain: str, query: str) -> list[Evidence]:
        """Gap-fill web search (newsroom, blogs)."""


class JobBoardProvider(Protocol):
    async def list_jobs(self, company: str, domain: str) -> list[Evidence]:
        """Open roles from public ATS boards. team_hint carries the department/division."""


class FilingsProvider(Protocol):
    async def recent_filings(self, company: str, domain: str) -> list[Evidence]:
        """10-K / 20-F excerpts. Empty for private companies."""


class ContactProvider(Protocol):
    async def find_contact(self, domain: str, team_name: str, function: str | None) -> FoundContact | None:
        """Best contact for a team. Costs a credit in live mode, so call only for a claimed team."""


class LLMProvider(Protocol):
    async def complete_json(self, task: str, prompt: str, *, model: str, context: dict[str, Any]) -> LLMResult:
        """Run one structured task. `task` names the prompt (discover_teams, propose_project, draft_email)."""


class MailProvider(Protocol):
    async def create_draft(self, to: str, subject: str, body: str) -> str:
        """Create a draft in the sender's mailbox and return its id. Never sends."""


@dataclass
class Providers:
    mode: str
    search: SearchProvider
    jobs: JobBoardProvider
    filings: FilingsProvider
    contacts: ContactProvider
    llm: LLMProvider
    mail: MailProvider
