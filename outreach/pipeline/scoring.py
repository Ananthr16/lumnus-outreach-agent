"""Step 3: scoring. Plain Python, no model call, so scores are cheap, repeatable and explainable.

Score parts (100 total), each with a reason the Compare teams screen shows under the number:
    evidence   0-30  how many signals point at this team
    fit        0-30  overlap with the Lumnus service catalog
    recency    0-20  age of the newest signal
    diversity  0-10  independent source kinds (job post, filing, press, blog)
    warm       0-10  a warm connection at this team
"""

from __future__ import annotations

import json
from datetime import UTC, datetime

from ..db import Database, now


def _age_days(value: str | None) -> float | None:
    if not value:
        return None
    try:
        dt = datetime.fromisoformat(value)
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=UTC)
    return (now() - dt).total_seconds() / 86400


def score_team(signals: list[dict], catalog: list[dict], has_warm: bool) -> tuple[float, dict, str | None]:
    parts: dict[str, dict] = {}
    n = len(signals)
    kinds = sorted({s["kind"] for s in signals})
    parts["evidence"] = {"score": min(30, n * 10), "max": 30,
                         "reason": f"{n} signal{'s' if n != 1 else ''} ({', '.join(kinds) or 'none'})"}

    text = " ".join(f"{s.get('title') or ''} {s.get('quote') or ''}" for s in signals).lower()
    best_service, best_hits = None, 0
    for service in catalog:
        hits = sum(1 for kw in service.get("keywords", []) if kw in text)
        if hits > best_hits:
            best_service, best_hits = service["name"], hits
    parts["fit"] = {"score": min(30, best_hits * 10), "max": 30,
                    "reason": f"Matches '{best_service}' ({best_hits} keyword{'s' if best_hits != 1 else ''})"
                    if best_service else "No match with the service catalog"}

    ages = [a for a in (_age_days(s.get("published_at")) for s in signals) if a is not None]
    newest = min(ages) if ages else None
    if newest is None:
        rec, why = 0, "No dated signals"
    elif newest <= 30:
        rec, why = 20, f"Newest signal {newest:.0f} days old"
    elif newest <= 90:
        rec, why = 12, f"Newest signal {newest:.0f} days old"
    elif newest <= 365:
        rec, why = 5, f"Newest signal {newest:.0f} days old"
    else:
        rec, why = 0, "All signals over a year old (stale)"
    parts["recency"] = {"score": rec, "max": 20, "reason": why}

    parts["diversity"] = {"score": min(10, (len(kinds) - 1) * 5) if kinds else 0, "max": 10,
                          "reason": "Single source" if len(kinds) <= 1 else f"{len(kinds)} independent source kinds"}
    parts["warm"] = {"score": 10 if has_warm else 0, "max": 10,
                     "reason": "Warm connection at this team" if has_warm else "No warm connection"}

    total = float(sum(p["score"] for p in parts.values()))
    return total, parts, best_service


def score_company(db: Database, company_id: int, warm_team_id: int | None = None) -> None:
    catalog = db.catalog()
    teams = db.all("SELECT id, name FROM teams WHERE company_id = ?", (company_id,))
    with db.tx():
        for t in teams:
            signals = db.all("SELECT kind, title, quote, published_at FROM signals WHERE team_id = ?", (t["id"],))
            total, parts, service = score_team(signals, catalog, has_warm=(t["id"] == warm_team_id))
            rationale = f"Best service match: {service}" if service else "Weak catalog match"
            db.execute("UPDATE teams SET score = ?, score_breakdown = ?, rationale = ? WHERE id = ?",
                       (total, json.dumps(parts), rationale, t["id"]))
