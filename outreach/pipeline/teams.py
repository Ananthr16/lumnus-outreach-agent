"""Step 2: team discovery. Ask the extraction model which teams the evidence points to."""

from __future__ import annotations

import json

from ..config import get_config
from ..db import Database
from ..keys import team_key
from ..providers.base import Evidence, LLMResult, Providers

PROMPT = """You are helping a student consulting group find teams at {company} to pitch.
From the evidence below, list the distinct teams (departments, divisions or product groups).
Return JSON: {{"teams": [{{"name": str, "function": str, "evidence_ids": [int]}}]}}.
Only use teams the evidence names. Do not invent teams.

Evidence:
{evidence}
"""


async def discover_teams(
    db: Database, providers: Providers, company: dict, evidence_in: list[Evidence]
) -> tuple[list[int], LLMResult]:
    signals = db.all("SELECT id, kind, url, title, quote FROM signals WHERE company_id = ?", (company["id"],))
    # Job boards tag roles with a department; pass it along as a hint (not stored).
    hints = {e.url: e.team_hint for e in evidence_in}
    evidence = [{**s, "team_hint": hints.get(s["url"])} for s in signals]
    result = await providers.llm.complete_json(
        "discover_teams",
        PROMPT.format(company=company["name"], evidence=json.dumps(evidence, indent=1)),
        model=get_config().extract_model,
        context={"company": company["name"], "evidence": evidence},
    )
    team_ids: list[int] = []
    with db.tx():
        for t in result.data.get("teams", []):
            key = team_key(t["name"])
            db.execute(
                "INSERT INTO teams (company_id, name, team_key, function) VALUES (?, ?, ?, ?) "
                "ON CONFLICT (company_id, team_key) DO NOTHING",
                (company["id"], t["name"], key, t.get("function")),
            )
            team_id = db.scalar("SELECT id FROM teams WHERE company_id = ? AND team_key = ?", (company["id"], key))
            team_ids.append(team_id)
            for sid in t.get("evidence_ids", []):
                db.execute("UPDATE signals SET team_id = ? WHERE id = ? AND company_id = ?", (team_id, sid, company["id"]))
    return team_ids, result

