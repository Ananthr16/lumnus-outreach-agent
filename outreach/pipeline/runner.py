"""Runs the four pipeline steps for one company and records time and cost in the runs table.

Fail closed: if a step fails, the run is marked failed with the step name, and no draft is made
from partial research. The Company page shows the failed step with a Retry button.
"""

from __future__ import annotations

import json
import time
from collections.abc import Callable

from ..config import MOCK_COST_PER_1K_TOKENS
from ..db import Database, iso, now
from ..keys import similarity, team_key
from ..models import CLOSED_STATES
from ..providers.base import LLMResult, Providers
from .drafting import draft_for_team
from .research import confidence, gather_evidence, store_signals
from .scoring import score_company
from .teams import discover_teams

STEPS = ["research", "team discovery", "scoring", "drafting"]
ProgressFn = Callable[[str, str], None]  # (step, message)


def _cost(results: list[LLMResult], mode: str) -> tuple[int, int, float]:
    tin = sum(r.tokens_in for r in results)
    tout = sum(r.tokens_out for r in results)
    cost = sum(r.cost_usd or (r.tokens_in + r.tokens_out) / 1000 * MOCK_COST_PER_1K_TOKENS.get(r.model, 0.01)
               for r in results)
    return tin, tout, round(cost, 4)


def _warm_team(db: Database, company_id: int, warm: dict | None) -> int | None:
    """Match the warm contact's team/title text to the closest discovered team; fall back to the top team."""
    if not warm:
        return None
    if warm.get("team_id"):
        return warm["team_id"]
    teams = db.all("SELECT id, team_key FROM teams WHERE company_id = ?", (company_id,))
    if not teams:
        return None
    hint = team_key(f"{warm.get('title') or ''} {warm.get('warm_how_known') or ''}")
    best = max(teams, key=lambda t: similarity(t["team_key"], hint) + (1 if t["team_key"] in hint else 0))
    db.execute("UPDATE contacts SET team_id = ? WHERE id = ?", (best["id"], warm["id"]))
    return best["id"]


async def run_company(db: Database, providers: Providers, company_id: int, user_id: str | None,
                      progress: ProgressFn | None = None) -> int:
    say = progress or (lambda step, msg: None)
    company = db.one("SELECT * FROM companies WHERE id = ?", (company_id,))
    if company is None:
        raise ValueError(f"No company {company_id}")
    run_id = db.execute("INSERT INTO runs (company_id, started_by, provider_mode) VALUES (?, ?, ?)",
                        (company_id, user_id, providers.mode))
    db.execute("UPDATE companies SET status = 'researching' WHERE id = ?", (company_id,))
    steps: list[dict] = []
    llm_results: list[LLMResult] = []
    current = STEPS[0]

    def finish_step(name: str, started: float, results: list[LLMResult] | None = None, **extra) -> None:
        tin, tout, cost = _cost(results or [], providers.mode)
        steps.append({"step": name, "seconds": round(time.perf_counter() - started, 2), "tokens_in": tin,
                      "tokens_out": tout, "cost_usd": cost, **extra})

    try:
        current = "research"
        t0 = time.perf_counter()
        say(current, "Reading job boards, filings and news")
        evidence = await gather_evidence(providers, company["name"], company["domain"])
        added = store_signals(db, company_id, evidence)
        finish_step(current, t0, signals_added=added)

        current = "team discovery"
        t0 = time.perf_counter()
        say(current, f"Finding teams in {len(evidence)} signals")
        team_ids, res = await discover_teams(db, providers, company, evidence)
        llm_results.append(res)
        finish_step(current, t0, [res], teams=len(team_ids))

        current = "scoring"
        t0 = time.perf_counter()
        say(current, "Scoring teams against the service catalog")
        warm = db.one("SELECT c.*, p.name AS warm_owner_name FROM contacts c LEFT JOIN profiles p "
                      "ON p.id = c.warm_owner_id WHERE c.company_id = ? AND c.source = 'warm' LIMIT 1", (company_id,))
        warm_team_id = _warm_team(db, company_id, warm)
        score_company(db, company_id, warm_team_id)
        finish_step(current, t0)

        current = "drafting"
        t0 = time.perf_counter()
        min_signals = db.rule("min_signals_to_show_team")
        teams = db.all(
            "SELECT t.*, (SELECT COUNT(*) FROM signals s WHERE s.team_id = t.id) AS n_signals FROM teams t "
            "WHERE t.company_id = ? ORDER BY t.score DESC", (company_id,))
        closed = ",".join(f"'{s.value}'" for s in CLOSED_STATES)
        drafted = 0
        step_results: list[LLMResult] = []
        for team in teams:
            if team["n_signals"] < min_signals:
                continue  # weak idea: scored and shown behind "Show weak ideas", but not drafted
            if db.scalar(f"SELECT 1 FROM drafts WHERE team_id = ? AND state NOT IN ({closed})", (team["id"],)):
                continue  # already has an open draft (re-run research)
            say(current, f"Drafting a pitch for {team['name']}")
            warm_for_team = warm if (warm and team["id"] == warm_team_id) else None
            step_results += await draft_for_team(db, providers, company, team, warm_for_team)
            drafted += 1
        llm_results += step_results
        finish_step(current, t0, step_results, drafts=drafted)

        tin, tout, cost = _cost(llm_results, providers.mode)
        db.execute(
            "UPDATE runs SET status = 'done', steps = ?, tokens_in = ?, tokens_out = ?, cost_usd = ?, "
            "search_credits = ?, finished_at = ? WHERE id = ?",
            (json.dumps(steps), tin, tout, cost, 1, iso(now()), run_id))
        db.execute("UPDATE companies SET status = 'ready', confidence = ? WHERE id = ?",
                   (confidence(evidence), company_id))
        say("done", f"Found {len(team_ids)} teams, drafted {drafted} pitches")
    except Exception as exc:  # fail closed and record the failing step
        db.execute("UPDATE runs SET status = 'failed', failed_step = ?, error = ?, steps = ?, finished_at = ? "
                   "WHERE id = ?", (current, f"{type(exc).__name__}: {exc}", json.dumps(steps), iso(now()), run_id))
        db.execute("UPDATE companies SET status = 'failed' WHERE id = ?", (company_id,))
        raise
    return run_id
