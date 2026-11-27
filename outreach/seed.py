"""Seed demo users and, optionally, the three demo companies.

    python -m outreach.seed            # users only
    python -m outreach.seed --demo     # users + Duolingo (warm), Airbnb (name only), Spotify (standard)
    python -m outreach.seed --reset    # delete the local DB first

Sign-in is mocked for now: the sidebar lets you pick one of these users.
Supabase Auth with Google replaces that later; roles stay in the profiles table.
"""

from __future__ import annotations

import argparse
import asyncio
from pathlib import Path

from . import services
from .config import get_config
from .db import Database, open_db
from .providers import get_providers

DEMO_USERS = [
    ("u-member", "Morgan (Member)", "morgan@lumnus.example", "member"),
    ("u-casey", "Casey (Consultant)", "casey@lumnus.example", "consultant"),
    ("u-riley", "Riley (Consultant)", "riley@lumnus.example", "consultant"),
    ("u-avery", "Avery (Approver)", "avery@lumnus.example", "approver"),
    ("u-jamie", "Jamie (Admin)", "jamie@lumnus.example", "admin"),
]

# The warm contact is a placeholder. Replace it with the real person someone on the team knows.
DEMO_WARM = {
    "name": "Taylor Brooks (placeholder)",
    "title": "Duolingo English Test partnerships",
    "email": "taylor.brooks@example.com",
    "how_known": "Duolingo English Test: alum of our university (placeholder)",
    "region": "US",
    "seniority": "manager",
}


def seed_users(db: Database) -> None:
    for uid, name, email, role in DEMO_USERS:
        db.execute("INSERT OR IGNORE INTO profiles (id, name, email, role) VALUES (?, ?, ?, ?)", (uid, name, email, role))


async def seed_demo(db: Database) -> None:
    providers = get_providers("mock")
    member = services.get_user(db, "u-member")
    casey = services.get_user(db, "u-casey")
    plan = [
        ("Duolingo", "duolingo.com", casey, DEMO_WARM),   # warm connection (Casey knows the contact)
        ("Airbnb", "airbnb.com", member, None),           # name only
        ("Spotify", "spotify.com", member, None),         # standard run
    ]
    for name, domain, user, warm in plan:
        if services.find_company_matches(db, name, domain):
            continue
        cid = services.add_company(db, user, name, domain, warm=warm)
        job = services.queue_research(db, user, cid)
        await services.process_job(db, providers, job)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--demo", action="store_true")
    parser.add_argument("--reset", action="store_true")
    args = parser.parse_args()
    path = get_config().db_path
    if args.reset:
        for suffix in ("", "-wal", "-shm"):
            Path(path + suffix).unlink(missing_ok=True)
    db = open_db(path)
    seed_users(db)
    if args.demo:
        asyncio.run(seed_demo(db))
    print(f"Seeded {path}")


if __name__ == "__main__":
    main()
