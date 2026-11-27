"""Who may do what. Mirrors the role table in the UI design doc.

Every backend action in services.py calls `require()` before it writes, and the UI calls `can()`
only to grey out buttons. So a future Next.js front end (or Supabase RLS) can reuse the same rules.
"""

from __future__ import annotations

from .config import get_config
from .models import ActionError, Role, User

# action -> roles allowed. "own" restrictions (own drafts, own claimed teams) are checked in services.
_RULES: dict[str, set[Role]] = {
    "add_company": {Role.MEMBER, Role.CONSULTANT, Role.APPROVER, Role.ADMIN},
    "view": {Role.MEMBER, Role.CONSULTANT, Role.APPROVER, Role.ADMIN},
    "rerun_research": {Role.CONSULTANT, Role.APPROVER, Role.ADMIN},
    "claim_team": {Role.CONSULTANT, Role.APPROVER},
    "edit_draft": {Role.CONSULTANT, Role.APPROVER},
    "submit_draft": {Role.CONSULTANT, Role.APPROVER},
    "approve": {Role.APPROVER},
    "create_gmail_draft": {Role.CONSULTANT, Role.APPROVER},
    "log_outcome": {Role.CONSULTANT, Role.APPROVER},
    "override": {Role.APPROVER},
    "request_override": {Role.CONSULTANT},
    "dnc_add": {Role.MEMBER, Role.CONSULTANT, Role.APPROVER, Role.ADMIN},
    "dnc_remove": {Role.APPROVER, Role.ADMIN},
    "manage_settings": {Role.ADMIN},
    "see_all_runs": {Role.APPROVER, Role.ADMIN},
    "see_contact_email": {Role.APPROVER},  # plus the team's owner, checked in the UI helper
    "find_contact": {Role.CONSULTANT, Role.APPROVER},
}

_EXPLAIN: dict[str, str] = {
    "approve": "Only an approver who didn't write this can approve.",
    "override": "Only an Approver can override a block, with a written reason.",
    "manage_settings": "Only Admins can change users, roles, the catalog and rules.",
    "dnc_remove": "Only an Approver or Admin can remove a do-not-contact entry.",
    "claim_team": "Only Consultants and Approvers can claim a team.",
    "rerun_research": "Members can add companies but not re-run research.",
}


def can(user: User, action: str) -> bool:
    allowed = set(_RULES.get(action, set()))
    if action == "approve" and get_config().consultants_can_approve:
        allowed.add(Role.CONSULTANT)
    return user.role in allowed


def explain(action: str) -> str:
    return _EXPLAIN.get(action, f"Your role can't do this ({action}).")


def require(user: User, action: str) -> None:
    if not can(user, action):
        raise ActionError(explain(action))
