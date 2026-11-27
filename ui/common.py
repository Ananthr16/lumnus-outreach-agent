"""Shared Streamlit helpers. Pages only read from the DB and call outreach.services for writes."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from typing import Any

import streamlit as st

from outreach import permissions, services
from outreach.config import get_config
from outreach.db import Database, open_db
from outreach.models import STATE_LABELS, ActionError, DraftState, Role, User
from outreach.providers import Providers, get_providers
from outreach.seed import seed_users

from .theme import avatar, esc, html_block


@st.cache_resource
def get_db() -> Database:
    db = open_db(get_config().db_path)
    seed_users(db)  # mock sign-in needs at least the demo users
    return db


@st.cache_resource
def providers() -> Providers:
    return get_providers()


def current_user() -> User:
    db = get_db()
    users = services.list_users(db)
    ids = [u.id for u in users]
    default = st.session_state.get("user_id", "u-casey")
    idx = ids.index(default) if default in ids else 0
    with st.sidebar:
        st.space("small")
        html_block('<div class="lx-side-label">Signed in as</div>')
        uid = st.selectbox("User", ids, index=idx, format_func=lambda i: next(u.name for u in users if u.id == i),
                           label_visibility="collapsed", help="Mock sign-in: pick who you are.")
        user = services.get_user(db, uid)
        html_block(f'<div style="display:flex;gap:0.6rem;align-items:center;margin:0.2rem 0 0.9rem 0">'
                   f'{avatar(user.name, 30, round_=True)}<div style="font-size:0.8rem;color:#8C98BD;line-height:1.3">'
                   f'{esc(user.email)}<br><span style="color:#C9D2EA;font-weight:600">'
                   f'{esc(user.role.value.capitalize())}</span></div></div>')
        if get_config().provider_mode == "mock":
            html_block('<div class="lx-mock"><b>Mock mode.</b> Fake data, no API calls, and nothing is ever sent.</div>')
    st.session_state["user_id"] = uid
    return user


def run_async(coro):
    return asyncio.run(coro)


def act(fn: Callable[..., Any], *args, success: str | None = None, **kwargs) -> Any:
    """Call a backend action and show its error instead of crashing the page."""
    try:
        result = fn(*args, **kwargs)
    except ActionError as exc:
        st.error(str(exc))
        return None
    if success:
        st.session_state["_flash"] = success
    return result if result is not None else True


def flash() -> None:
    msg = st.session_state.pop("_flash", None)
    if msg:
        st.success(msg)


def go(page_key: str, **state) -> None:
    st.session_state.update(state)
    st.switch_page(st.session_state["_pages"][page_key])


def state_label(state: str) -> str:
    if state == "ready":
        return "Ready"
    try:
        return STATE_LABELS[DraftState(state)]
    except ValueError:
        return state


STATE_COLOR = {
    "Ready": "gray", "Claimed": "blue", "Awaiting approval": "orange", "Changes requested": "orange",
    "Approved": "green", "Gmail draft": "green", "Sent": "violet", "Replied": "green", "No reply": "gray",
    "Opted out": "red", "Blocked": "red", "Paused": "gray", "Rejected": "gray", "Researching": "blue",
    "Weak idea": "gray",
}


def badge(label: str) -> str:
    return f":{STATE_COLOR.get(label, 'gray')}[**{label}**]"


def can_see_email(user: User, draft: dict | None) -> bool:
    if user.role == Role.APPROVER:
        return True
    return bool(draft and draft.get("author_id") == user.id)


def disabled_reason(user: User, action: str) -> str | None:
    return None if permissions.can(user, action) else permissions.explain(action)


def team_status(db: Database, team: dict) -> tuple[str, dict | None]:
    """Tracker status for a team: its open draft's state, else its latest draft, else Ready / Weak idea."""
    d = db.one("SELECT * FROM drafts WHERE team_id = ? ORDER BY (state IN ('sent','replied','no_reply','opted_out',"
               "'rejected','superseded')), id DESC LIMIT 1", (team["id"],))
    if d is None:
        return "Weak idea", None
    if d["state"] == "draft" and not d["author_id"]:
        return "Ready", d
    return state_label(d["state"]), d
