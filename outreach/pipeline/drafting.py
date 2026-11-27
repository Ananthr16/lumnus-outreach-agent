"""Step 4: drafting. Propose a project per team, then write a pitch draft with numbered claim markers.

Drafts are created with no author. A consultant becomes the author by claiming the team.
Nothing in this step contacts anyone.
"""

from __future__ import annotations

from ..config import get_config
from ..db import Database
from ..keys import name_key
from ..providers.base import LLMResult, Providers
from .verify import claim_status

PROPOSE_PROMPT = """Company: {company}. Team: {team} ({function}).
Evidence: {evidence}
Lumnus services: {catalog}
Propose ONE 6-8 week project a student consulting team can deliver for this team.
Return JSON: {{"title": str, "summary": str, "service": str}}."""

DRAFT_PROMPT = """Write a short, plain cold email from Lumnus Consulting to {team} at {company}.
Project: {title}. {summary}
Cite each factual claim with a marker like [1] that maps to one evidence URL.
Return JSON: {{"subject": str, "body": str, "claims": [{{"marker": int, "text": str, "evidence_url": str | null}}]}}.
Evidence: {evidence}"""


def suggested_role(team_name: str) -> str:
    return f"Head of {team_name}"


async def draft_for_team(db: Database, providers: Providers, company: dict, team: dict,
                         warm_contact: dict | None) -> list[LLMResult]:
    cfg = get_config()
    signals = db.all("SELECT id, url, title, quote, kind, published_at FROM signals WHERE team_id = ? "
                     "ORDER BY published_at DESC", (team["id"],))
    ev = [{"url": s["url"], "title": s["title"], "quote": s["quote"]} for s in signals]
    service = (team.get("rationale") or "").removeprefix("Best service match: ") or None
    ctx = {"company": company["name"], "company_key": name_key(company["name"]), "team": team["name"],
           "team_key": team["team_key"], "service": service, "evidence": ev}

    proposal = await providers.llm.complete_json(
        "propose_project",
        PROPOSE_PROMPT.format(company=company["name"], team=team["name"], function=team.get("function"),
                              evidence=ev, catalog=db.catalog()),
        model=cfg.draft_model, context=ctx,
    )
    p = proposal.data
    first_name = warm_contact["name"].split()[0] if warm_contact else None
    warm_name = None
    if warm_contact and warm_contact.get("warm_owner_name"):
        warm_name = warm_contact["warm_owner_name"]
    draft = await providers.llm.complete_json(
        "draft_email",
        DRAFT_PROMPT.format(team=team["name"], company=company["name"], title=p["title"], summary=p["summary"],
                            evidence=ev),
        model=cfg.draft_model,
        context={**ctx, "project_title": p["title"], "project_summary": p["summary"],
                 "contact_first_name": first_name, "warm_name": warm_name},
    )
    d = draft.data
    by_url = {s["url"]: s for s in signals}
    with db.tx():
        draft_id = db.execute(
            "INSERT INTO drafts (team_id, contact_id, project_title, project_summary, subject, body, ai_subject, "
            "ai_body, suggested_role) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (team["id"], warm_contact["id"] if warm_contact else None, p["title"], p["summary"], d["subject"],
             d["body"], d["subject"], d["body"], None if warm_contact else suggested_role(team["name"])),
        )
        for c in d.get("claims", []):
            sig = by_url.get(c.get("evidence_url") or "")
            db.execute(
                "INSERT INTO draft_claims (draft_id, marker, claim_text, signal_id, status) VALUES (?, ?, ?, ?, ?)",
                (draft_id, c["marker"], c["text"], sig["id"] if sig else None, claim_status(c["text"], sig)),
            )
    return [proposal, draft]
