"""Step 1: research. Gather public evidence about a company and store it as signals."""

from __future__ import annotations

import asyncio

from ..db import Database
from ..providers.base import Evidence, Providers


async def gather_evidence(providers: Providers, company: str, domain: str) -> list[Evidence]:
    jobs, filings, press = await asyncio.gather(
        providers.jobs.list_jobs(company, domain),
        providers.filings.recent_filings(company, domain),
        providers.search.search(company, domain, f"{company} newsroom engineering blog"),
    )
    return [*jobs, *filings, *press]


def store_signals(db: Database, company_id: int, evidence: list[Evidence]) -> int:
    """Insert new signals; the (company_id, url) unique key skips ones we already have. Returns new count."""
    added = 0
    with db.tx():
        for ev in evidence:
            cur = db.conn.execute(
                "INSERT INTO signals (company_id, kind, url, title, quote, published_at) VALUES (?, ?, ?, ?, ?, ?) "
                "ON CONFLICT (company_id, url) DO NOTHING",
                (company_id, ev.kind, ev.url, ev.title, ev.quote, ev.published_at),
            )
            added += cur.rowcount
    return added


def confidence(evidence: list[Evidence]) -> str:
    kinds = {e.kind for e in evidence}
    if "filing" in kinds and "job_post" in kinds:
        return "High"
    if "job_post" in kinds and len(evidence) >= 4:
        return "Medium"
    return "Low (careers + news only)"
