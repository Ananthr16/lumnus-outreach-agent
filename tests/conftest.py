import asyncio

import pytest

from outreach import services
from outreach.db import Database
from outreach.providers import get_providers
from outreach.providers import mock as mock_mod
from outreach.seed import DEMO_WARM, seed_users

mock_mod.MOCK_LATENCY_SECONDS = 0


@pytest.fixture
def db() -> Database:
    d = Database(":memory:")
    d.init_schema()
    seed_users(d)
    return d


@pytest.fixture
def providers():
    return get_providers("mock")


@pytest.fixture
def users(db):
    return {k: services.get_user(db, f"u-{k}") for k in ("member", "casey", "riley", "avery", "jamie")}


def research(db, providers, user, name, domain, warm=None) -> int:
    cid = services.add_company(db, user, name, domain, warm=warm)
    job = services.queue_research(db, user, cid)
    asyncio.run(services.process_job(db, providers, job))
    return cid


@pytest.fixture
def airbnb(db, providers, users):
    return research(db, providers, users["member"], "Airbnb", "airbnb.com")


@pytest.fixture
def duolingo(db, providers, users):
    return research(db, providers, users["casey"], "Duolingo", "duolingo.com", warm=DEMO_WARM)


def top_draft(db, company_id) -> int:
    return db.scalar("SELECT d.id FROM drafts d JOIN teams t ON t.id = d.team_id WHERE t.company_id = ? "
                     "ORDER BY t.score DESC, d.id LIMIT 1", (company_id,))


def make_ready(db, user, draft_id, *, email="lead@example.com", seniority="manager", region="US"):
    """Claim, resolve claims, add a verified contact: a draft that can be submitted and approved."""
    team_id = db.scalar("SELECT team_id FROM drafts WHERE id = ?", (draft_id,))
    services.claim_team(db, user, team_id)
    for c in db.all("SELECT id FROM draft_claims WHERE draft_id = ? AND status = 'needs_verification'", (draft_id,)):
        services.resolve_claim(db, user, c["id"], "remove")
    services.set_contact(db, user, draft_id, name="Lee Lead", title="Lead", email=email, verified=True,
                         region=region, seniority=seniority)
    return draft_id
