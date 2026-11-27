"""Screen 1: My queue (home). Tabs of work; one click opens the item."""

from __future__ import annotations

import streamlit as st

from outreach import permissions
from outreach.db import days_ago

from .common import badge, current_user, flash, get_db, go, state_label

_BASE = ("SELECT d.id, d.state, d.version, d.project_title, d.author_id, d.approvals_needed, t.name AS team, "
         "c.name AS company, c.id AS company_id, p.name AS author FROM drafts d JOIN teams t ON t.id = d.team_id "
         "JOIN companies c ON c.id = t.company_id LEFT JOIN profiles p ON p.id = d.author_id ")


def _rows(rows: list[dict], key: str, empty: str) -> None:
    if not rows:
        st.info(empty)
        return
    for r in rows:
        with st.container(border=True):
            a, b, c = st.columns([5, 2, 1])
            a.markdown(f"**{r['company']} · {r['team']}**  \n{r['project_title']}")
            b.markdown(badge(state_label(r["state"])) + (f"  \nby {r['author']}" if r.get("author") else ""))
            if c.button("Open", key=f"{key}-{r['id']}"):
                go("draft", draft_id=r["id"])


def render() -> None:
    user = current_user()
    db = get_db()
    st.title("My queue")
    flash()

    to_approve = []
    if permissions.can(user, "approve"):
        to_approve = db.all(
            _BASE + "WHERE d.state = 'awaiting_approval' AND COALESCE(d.author_id, '') <> ? AND NOT EXISTS ("
            "SELECT 1 FROM approvals a WHERE a.draft_id = d.id AND a.draft_version = d.version AND a.approver_id = ?)"
            " ORDER BY d.updated_at", (user.id, user.id))
    mine = db.all(_BASE + "WHERE d.author_id = ? AND d.state IN ('draft', 'changes_requested', 'awaiting_approval', "
                  "'approved', 'gmail_draft', 'blocked', 'paused') ORDER BY d.updated_at DESC", (user.id,))
    follow_ups = db.all(
        _BASE + "WHERE d.author_id = ? AND d.state = 'sent' AND EXISTS (SELECT 1 FROM outreach_log l WHERE "
        "l.draft_id = d.id AND l.event = 'sent' AND l.at <= ?)", (user.id, days_ago(db.rule("follow_up_after_days"))))
    ready = db.all(_BASE + "WHERE d.author_id IS NULL AND d.state = 'draft' ORDER BY c.name") \
        if permissions.can(user, "claim_team") else []

    tabs = st.tabs([f"To approve ({len(to_approve)})", f"My drafts ({len(mine)})",
                    f"Follow-ups due ({len(follow_ups)})", f"Ready to claim ({len(ready)})"])
    with tabs[0]:
        if not permissions.can(user, "approve"):
            st.caption(permissions.explain("approve"))
        _rows(to_approve, "appr", "Nothing waiting for your approval.")
    with tabs[1]:
        _rows(mine, "mine", "You have no open drafts. Claim a team from a company page.")
    with tabs[2]:
        _rows(follow_ups, "fu", "No follow-ups due.")
    with tabs[3]:
        if not permissions.can(user, "claim_team"):
            st.caption(permissions.explain("claim_team"))
        _rows(ready, "ready", "No unclaimed teams. Add a company to find some.")

    st.divider()
    if st.button("Add a company", type="primary"):
        go("add")
