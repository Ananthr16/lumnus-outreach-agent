"""Normalization used for dedupe keys. The database enforces uniqueness on these values."""

from __future__ import annotations

import re
from difflib import SequenceMatcher
from urllib.parse import urlparse

_COMPANY_SUFFIXES = {
    "inc", "incorporated", "corp", "corporation", "co", "company", "llc", "ltd", "limited",
    "plc", "gmbh", "sa", "ag", "holdings", "group", "technologies", "technology",
}
_TEAM_FILLER = {"team", "group", "the", "org", "organization", "department", "dept", "division", "and", "&"}


def _words(text: str) -> list[str]:
    return re.findall(r"[a-z0-9]+", text.lower())


def name_key(company_name: str) -> str:
    """'Airbnb, Inc.' and 'airbnb' both become 'airbnb'."""
    words = [w for w in _words(company_name) if w not in _COMPANY_SUFFIXES]
    return " ".join(words) or " ".join(_words(company_name))


def team_key(team_name: str) -> str:
    """'The Data Platform Team' and 'data platform' both become 'data platform'."""
    words = [w for w in _words(team_name) if w not in _TEAM_FILLER]
    return " ".join(words) or " ".join(_words(team_name))


def normalize_domain(value: str) -> str:
    """'https://www.Airbnb.com/about' -> 'airbnb.com'."""
    value = value.strip().lower()
    if not value:
        return value
    if "//" not in value:
        value = "//" + value
    host = urlparse(value).hostname or ""
    return host.removeprefix("www.")


def similarity(a: str, b: str) -> float:
    """Stand-in for Postgres pg_trgm similarity() in local mode."""
    return SequenceMatcher(None, a, b).ratio()
