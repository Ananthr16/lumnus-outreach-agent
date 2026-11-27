"""Mock pipeline end to end on the three demo companies, plus the name-only and failure paths."""

import asyncio

import pytest

from outreach import services
from outreach.models import DuplicateCompany

from .conftest import research


def test_demo_companies(db, providers, users, airbnb, duolingo):
    spotify = research(db, providers, users["member"], "Spotify", "spotify.com")
    for cid in (airbnb, duolingo, spotify):
        assert db.scalar("SELECT status FROM companies WHERE id = ?", (cid,)) == "ready"
        assert db.scalar("SELECT COUNT(*) FROM teams WHERE company_id = ?", (cid,)) >= 2
        drafts = db.all("SELECT d.* FROM drafts d JOIN teams t ON t.id = d.team_id WHERE t.company_id = ?", (cid,))
        assert drafts and all(d["state"] == "draft" and d["author_id"] is None for d in drafts)
        run = db.one("SELECT * FROM runs WHERE company_id = ?", (cid,))
        assert run["status"] == "done" and run["provider_mode"] == "mock" and run["cost_usd"] > 0


def test_teams_are_ranked_and_explained(db, airbnb):
    teams = db.all("SELECT * FROM teams WHERE company_id = ? ORDER BY score DESC", (airbnb,))
    assert teams[0]["name"] == "Business Operations and Growth"
    assert '"reason"' in teams[0]["score_breakdown"]


def test_weak_teams_are_not_drafted(db, airbnb):
    # Airbnb Marketing has one signal; min_signals_to_show_team is 2.
    t = db.one("SELECT id FROM teams WHERE company_id = ? AND name = 'Marketing'", (airbnb,))
    assert not db.scalar("SELECT 1 FROM drafts WHERE team_id = ?", (t["id"],))


def test_every_draft_has_verified_and_flagged_claims(db, airbnb):
    statuses = {r["status"] for r in db.all("SELECT status FROM draft_claims")}
    assert statuses == {"verified", "needs_verification"}


def test_warm_contact_attached_to_matching_team(db, duolingo):
    c = db.one("SELECT c.*, t.name AS team FROM contacts c JOIN teams t ON t.id = c.team_id WHERE c.source = 'warm'")
    assert c["team"] == "Duolingo English Test"
    d = db.one("SELECT * FROM drafts WHERE contact_id = ?", (c["id"],))
    assert d and "suggested I reach out" in d["body"]


def test_name_only_company_gets_generic_research(db, providers, users):
    cid = research(db, providers, users["member"], "Acme Robotics", "acmerobotics.com")
    assert db.scalar("SELECT COUNT(*) FROM drafts d JOIN teams t ON t.id = d.team_id WHERE t.company_id = ?", (cid,)) >= 1


def test_duplicate_company_is_caught(db, users, airbnb):
    with pytest.raises(DuplicateCompany):
        services.add_company(db, users["member"], "Airbnb, Inc.", "airbnb.io")
    with pytest.raises(DuplicateCompany):
        services.add_company(db, users["member"], "Air BnB Stays", "www.airbnb.com")
    assert services.find_company_matches(db, "airbnb")[0]["why"] == "same name"


def test_ambiguous_name_returns_choices(providers):
    names = [c.name for c in asyncio.run(services.resolve_company(providers, "Delta"))]
    assert names == ["Delta Air Lines", "Delta Faucet", "Delta Dental"]


def test_rerun_does_not_duplicate(db, providers, users, airbnb):
    before = db.scalar("SELECT COUNT(*) FROM drafts")
    job = services.queue_research(db, users["casey"], airbnb)
    asyncio.run(services.process_job(db, providers, job))
    assert db.scalar("SELECT COUNT(*) FROM drafts") == before
    assert db.scalar("SELECT COUNT(*) FROM signals WHERE company_id = ?", (airbnb,)) == 7


def test_member_cannot_rerun(db, users, airbnb):
    with pytest.raises(services.ActionError):
        services.queue_research(db, users["member"], airbnb)


def test_failure_fails_closed(db, providers, users):
    class Boom:
        async def complete_json(self, *a, **k):
            raise RuntimeError("model down")

    providers.llm = Boom()
    cid = services.add_company(db, users["member"], "Spotify", "spotify.com")
    job = services.queue_research(db, users["member"], cid)
    with pytest.raises(RuntimeError):
        asyncio.run(services.process_job(db, providers, job))
    run = db.one("SELECT * FROM runs WHERE company_id = ?", (cid,))
    assert run["status"] == "failed" and run["failed_step"] == "team discovery"
    assert db.scalar("SELECT COUNT(*) FROM drafts") == 0
