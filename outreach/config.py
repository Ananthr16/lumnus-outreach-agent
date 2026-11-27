"""App settings. Everything has a safe default so the prototype runs with no .env at all."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _env(name: str, default: str) -> str:
    return os.environ.get(name, default)


@dataclass(frozen=True)
class Config:
    # "mock" = no network, no API keys, no cost. "live" = real providers (not built yet).
    provider_mode: str = _env("OUTREACH_PROVIDERS", "mock")
    db_path: str = _env("OUTREACH_DB_PATH", str(ROOT / "data" / "outreach.db"))

    # Models the live providers will use (see the stack decision doc).
    extract_model: str = _env("OUTREACH_EXTRACT_MODEL", "claude-haiku-5-5")
    draft_model: str = _env("OUTREACH_DRAFT_MODEL", "claude-sonnet-5-5")

    # Prototype shortcut from the UI doc: a Consultant may approve drafts they did not write,
    # so the class demo needs only two people. The no-self-approval rule always holds.
    consultants_can_approve: bool = _env("OUTREACH_CONSULTANTS_CAN_APPROVE", "true").lower() == "true"


# Rule defaults. Admins can change these on the Admin screen (stored in the settings table).
DEFAULT_RULES: dict[str, int] = {
    "team_cooldown_days": 90,
    "approval_expiry_days": 14,
    "claim_expiry_days": 7,
    "follow_up_after_days": 7,
    "max_follow_ups": 2,
    "new_teams_per_company_per_week": 1,
    "min_signals_to_show_team": 2,
    "stale_source_months": 12,
}

# The services Lumnus can deliver. Team discovery scores each team against this list.
DEFAULT_SERVICE_CATALOG: list[dict[str, object]] = [
    {"name": "Market research and surveys", "keywords": ["survey", "research", "insight", "user", "student", "adoption"]},
    {"name": "Competitive analysis", "keywords": ["competitive", "market", "growth", "supply", "pricing", "expansion"]},
    {"name": "Go-to-market and growth strategy", "keywords": ["growth", "marketing", "campaign", "launch", "acquisition"]},
    {"name": "Operations and process improvement", "keywords": ["operations", "process", "support", "efficiency", "claims"]},
    {"name": "Data analysis and dashboards", "keywords": ["data", "analytics", "dashboard", "metrics", "churn"]},
]

# Rough per-call costs used to fill the runs table in mock mode, so the cost view has numbers.
# Live mode will record real token usage instead.
MOCK_COST_PER_1K_TOKENS = {"claude-haiku-5-5": 0.002, "claude-sonnet-5-5": 0.009}

EU_UK_REGIONS = {
    "AT", "BE", "BG", "HR", "CY", "CZ", "DK", "EE", "FI", "FR", "DE", "GR", "HU", "IE", "IT", "LV",
    "LT", "LU", "MT", "NL", "PL", "PT", "RO", "SK", "SI", "ES", "SE", "GB", "UK",
}

SENIOR_LEVELS = {"vp", "c_level", "founder"}


def get_config() -> Config:
    return Config()
