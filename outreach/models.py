"""Shared constants and small typed records used across the app."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum


class Role(StrEnum):
    MEMBER = "member"
    CONSULTANT = "consultant"
    APPROVER = "approver"
    ADMIN = "admin"


class DraftState(StrEnum):
    DRAFT = "draft"
    AWAITING_APPROVAL = "awaiting_approval"
    CHANGES_REQUESTED = "changes_requested"
    APPROVED = "approved"
    GMAIL_DRAFT = "gmail_draft"
    SENT = "sent"
    REPLIED = "replied"
    NO_REPLY = "no_reply"
    OPTED_OUT = "opted_out"
    REJECTED = "rejected"
    BLOCKED = "blocked"
    PAUSED = "paused"
    SUPERSEDED = "superseded"


# Must match the partial unique index drafts_one_open_per_team in both schema files.
CLOSED_STATES = {
    DraftState.SENT, DraftState.REPLIED, DraftState.NO_REPLY, DraftState.OPTED_OUT,
    DraftState.REJECTED, DraftState.SUPERSEDED,
}

# Labels for the tracker board, in pipeline order (from the UI doc).
TRACKER_COLUMNS = [
    "Researching", "Ready", "Claimed", "Awaiting approval", "Changes requested", "Approved",
    "Gmail draft", "Sent", "Replied", "No reply", "Opted out", "Blocked", "Paused", "Rejected",
]

STATE_LABELS = {
    DraftState.DRAFT: "Claimed",
    DraftState.AWAITING_APPROVAL: "Awaiting approval",
    DraftState.CHANGES_REQUESTED: "Changes requested",
    DraftState.APPROVED: "Approved",
    DraftState.GMAIL_DRAFT: "Gmail draft",
    DraftState.SENT: "Sent",
    DraftState.REPLIED: "Replied",
    DraftState.NO_REPLY: "No reply",
    DraftState.OPTED_OUT: "Opted out",
    DraftState.REJECTED: "Rejected",
    DraftState.BLOCKED: "Blocked",
    DraftState.PAUSED: "Paused",
    DraftState.SUPERSEDED: "Superseded",
}


@dataclass
class User:
    id: str
    name: str
    email: str
    role: Role


class ActionError(Exception):
    """Raised by a backend action when the role or state does not allow it. The message is user-facing."""


class DuplicateCompany(ActionError):
    def __init__(self, company_id: int, message: str):
        super().__init__(message)
        self.company_id = company_id


@dataclass
class GateResult:
    """Result of can_send(draft_id)."""

    allowed: bool
    blocks: list[str] = field(default_factory=list)       # stops an Approver can override, with a reason
    hard_blocks: list[str] = field(default_factory=list)  # never overridable (do-not-contact, opt-out)
    escalations: list[str] = field(default_factory=list)  # reasons a second approval is needed
    overridden: bool = False

    @property
    def approvals_needed(self) -> int:
        return 2 if self.escalations else 1
