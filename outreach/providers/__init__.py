from __future__ import annotations

from ..config import get_config
from .base import Providers


def get_providers(mode: str | None = None) -> Providers:
    mode = mode or get_config().provider_mode
    if mode == "mock":
        from .mock import MockContacts, MockFilings, MockJobBoards, MockLLM, MockMail, MockSearch

        return Providers("mock", MockSearch(), MockJobBoards(), MockFilings(), MockContacts(), MockLLM(), MockMail())
    if mode == "live":
        from .live import ClaudeLLM, EdgarFilings, GmailDrafts, HunterContacts, PublicJobBoards, TavilySearch

        return Providers("live", TavilySearch(), PublicJobBoards(), EdgarFilings(), HunterContacts(), ClaudeLLM(),
                         GmailDrafts())
    raise ValueError(f"Unknown OUTREACH_PROVIDERS={mode!r}; use 'mock' or 'live'.")


__all__ = ["Providers", "get_providers"]
