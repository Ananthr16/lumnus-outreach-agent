"""Claim verification. A claim is verified only if it links to a stored signal whose quote supports it.

Anything else is marked "needs_verification", which keeps the Approve button disabled.
The live version can add a cheap model check; the default stays fail-closed.
"""

from __future__ import annotations

import re


def _norm(text: str) -> str:
    return re.sub(r"[^a-z0-9 ]+", "", text.lower()).strip()


def claim_status(claim_text: str, signal: dict | None) -> str:
    if not signal or not signal.get("quote"):
        return "needs_verification"
    return "verified" if _norm(claim_text) in _norm(signal["quote"]) else "needs_verification"
