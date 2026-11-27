"""Mock providers: no network, no keys, no cost. Deterministic, so tests and demos repeat exactly."""

from __future__ import annotations

import asyncio
import itertools
from typing import Any

from . import fixtures
from .base import CompanyCandidate, Evidence, FoundContact, LLMResult

# Small delay so the UI's progress display is visible; tests set this to 0.
MOCK_LATENCY_SECONDS = 0.15

PROJECT_IDEAS = {
    ("duolingo", "duolingo english test"): (
        "Admissions office survey on English test use",
        "Survey US university admissions offices on how they use English proficiency tests, "
        "with a short adoption report the team can use in partner conversations.",
    ),
    ("airbnb", "business operations growth"): (
        "College-town supply scan",
        "Competitive scan of short-stay and Experiences supply in two college towns, with host interviews.",
    ),
    ("spotify", "operations business support"): (
        "Why students churn after graduation",
        "Student-plan research from a campus survey and app reviews on why students cancel after graduating.",
    ),
}


async def _pause() -> None:
    if MOCK_LATENCY_SECONDS:
        await asyncio.sleep(MOCK_LATENCY_SECONDS)


class MockSearch:
    async def resolve_company(self, name: str) -> list[CompanyCandidate]:
        await _pause()
        key = "".join(ch for ch in name.lower() if ch.isalnum())
        if key in fixtures.AMBIGUOUS:
            return list(fixtures.AMBIGUOUS[key])
        return [fixtures.lookup(name)["candidate"]]

    async def search(self, company: str, domain: str, query: str) -> list[Evidence]:
        await _pause()
        return list(fixtures.lookup(company)["press"])


class MockJobBoards:
    async def list_jobs(self, company: str, domain: str) -> list[Evidence]:
        await _pause()
        return list(fixtures.lookup(company)["jobs"])


class MockFilings:
    async def recent_filings(self, company: str, domain: str) -> list[Evidence]:
        await _pause()
        data = fixtures.lookup(company)
        return list(data["filings"]) if data["public"] else []


class MockContacts:
    def __init__(self) -> None:
        self.credits_used = 0

    async def find_contact(self, domain: str, team_name: str, function: str | None) -> FoundContact | None:
        await _pause()
        self.credits_used += 1
        data = fixtures.lookup(domain.split(".")[0])
        return data["contacts"].get(team_name)


class MockLLM:
    """Returns template output in the same JSON shapes the real prompts will ask Claude for."""

    async def complete_json(self, task: str, prompt: str, *, model: str, context: dict[str, Any]) -> LLMResult:
        await _pause()
        handler = getattr(self, f"_{task}")
        data = handler(context)
        tokens_in = max(200, len(prompt) // 4)
        tokens_out = max(100, len(str(data)) // 4)
        return LLMResult(data=data, model=model, tokens_in=tokens_in, tokens_out=tokens_out)

    def _discover_teams(self, ctx: dict[str, Any]) -> dict[str, Any]:
        functions = fixtures.lookup(ctx["company"]).get("functions", {})
        groups: dict[str, list[int]] = {}
        for ev in ctx["evidence"]:
            if ev.get("team_hint"):
                groups.setdefault(ev["team_hint"], []).append(ev["id"])
        return {
            "teams": [
                {"name": name, "function": functions.get(name, "Unknown"), "evidence_ids": ids}
                for name, ids in groups.items()
            ]
        }

    def _propose_project(self, ctx: dict[str, Any]) -> dict[str, Any]:
        key = (ctx["company_key"], ctx["team_key"])
        if key in PROJECT_IDEAS:
            title, summary = PROJECT_IDEAS[key]
        else:
            service = ctx.get("service") or "Market research and surveys"
            title = f"{service} for {ctx['team']}"
            summary = (f"A 6 to 8 week {service.lower()} project for {ctx['company']}'s {ctx['team']} team, "
                       "scoped around the priorities in their recent job posts.")
        return {"title": title, "summary": summary, "service": ctx.get("service")}

    def _draft_email(self, ctx: dict[str, Any]) -> dict[str, Any]:
        ev = ctx["evidence"]
        greeting = f"Hi {ctx['contact_first_name']}," if ctx.get("contact_first_name") else "Hello,"
        markers = itertools.count(1)
        claims, lines = [], []
        if ev:
            m = next(markers)
            claims.append({"marker": m, "text": ev[0]["quote"], "evidence_url": ev[0]["url"]})
            lines.append(f"I saw this in a recent {ctx['company']} post: \"{ev[0]['quote'].rstrip('.')}\" [{m}].")
        if len(ev) > 1:
            m = next(markers)
            claims.append({"marker": m, "text": ev[1]["quote"], "evidence_url": ev[1]["url"]})
            lines.append(f"And elsewhere: \"{ev[1]['quote'].rstrip('.')}\" [{m}].")
        # A deliberately unsupported claim, so the "Needs verification" path is visible in the demo.
        m = next(markers)
        claims.append({"marker": m, "text": f"this is a top priority for {ctx['team']} this quarter", "evidence_url": None})
        lines.append(f"It sounds like this is a top priority for {ctx['team']} this quarter [{m}].")

        warm = ""
        if ctx.get("warm_name"):
            warm = f"\n{ctx['warm_name']} suggested I reach out.\n"
        body = (
            f"{greeting}\n\n"
            "I'm with Lumnus Consulting, a student consulting group.\n"
            f"{warm}\n"
            + " ".join(lines)
            + f"\n\nWe'd like to propose a short project: {ctx['project_title']}. {ctx['project_summary']}\n\n"
            "Would you be open to a 20-minute call in the next few weeks?\n\n"
            "Best,\n{sender_name}\nLumnus Consulting\n\n"
            "If you'd rather not hear from us, reply \"no thanks\" and we won't contact you again."
        )
        subject = f"Idea for {ctx['company']}'s {ctx['team']} team: {ctx['project_title']}"
        return {"subject": subject, "body": body, "claims": claims}


class MockMail:
    def __init__(self) -> None:
        self.drafts: dict[str, dict[str, str]] = {}

    async def create_draft(self, to: str, subject: str, body: str) -> str:
        await _pause()
        draft_id = f"mock-gmail-draft-{len(self.drafts) + 1}"
        self.drafts[draft_id] = {"to": to, "subject": subject, "body": body}
        return draft_id
