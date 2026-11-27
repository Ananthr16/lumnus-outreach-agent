"""Screen 1: My queue (home). Tabs of work; one click opens the item."""

from __future__ import annotations

import streamlit as st

from outreach import permissions
from outreach.db import days_ago

from .common import current_user, flash, get_db, go, state_label
from .theme import avatar, empty, esc, html_block, kpis, page_header, status_pill

_BASE = ("SELECT d.id, d.state, d.version, d.project_title, d.author_id, d.approvals_needed, d.updated_at, "
         "t.name AS team, c.name AS company, c.id AS company_id, p.name AS author FROM drafts d JOIN teams t ON "
         "t.id = d.team_id JOIN companies c ON c.id = t.company_id LEFT JOIN profiles p ON p.id = d.author_id ")


def _rows(rows: list[dict], key: str, empty_title: str, empty_text: str, cta: str = "Open") -> None:
    if not rows:
        empty(empty_title, empty_text)
        return
    for r in rows:
        label = "Ready" if r["state"] == "draft" and not r["author_id"] else state_label(r["state"])
        with st.container(key=f"cardhover-{key}-{r['id']}"):
            a, b, c = st.columns([6, 2.2, 1.1], vertical_alignment="center")
            with a:
                html_block(f'<div class="lx-row">{avatar(r["company"], 40)}<div class="grow">'
                           f'<div class="t">{esc(r["company"])} <span class="lx-faint">/</span> {esc(r["team"])}</div>'
                           f'<div class="s">{esc(r["project_title"])}</div></div></div>')
            with b:
                who = f'<div class="lx-faint" style="margin-top:0.3rem">by {esc(r["author"])}</div>' if r.get("author") else ""
                html_block(f"<div>{status_pill(label)}{who}</div>")
            if c.button(cta, key=f"{key}-{r['id']}", width="stretch",
                        type="primary" if key == "appr" else "secondary"):
                go("draft", draft_id=r["id"])


def render() -> None:
    user = current_user()
    db = get_db()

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
    n_companies = db.scalar("SELECT COUNT(*) FROM companies")

    head, cta = st.columns([5, 1.3], vertical_alignment="bottom")
    with head:
        first = user.name.split(" ")[0]
        page_header(f"Welcome back, {first}", "Everything that needs you today, in one place.", eyebrow="My queue")
    with cta:
        if st.button("Add company", type="primary", icon=":material/add:", width="stretch"):
            go("add")
    flash()

    kpis([("Waiting for your approval", len(to_approve), "Drafts by other people"),
          ("Your open drafts", len(mine), "Claimed, in review or approved"),
          ("Follow-ups due", len(follow_ups), f"Sent over {db.rule('follow_up_after_days')} days ago"),
          ("Teams ready to claim", len(ready), f"Across {n_companies} companies")], accent_first=bool(to_approve))

    tabs = st.tabs([f"To approve · {len(to_approve)}", f"My drafts · {len(mine)}",
                    f"Follow-ups · {len(follow_ups)}", f"Ready to claim · {len(ready)}"])
    with tabs[0]:
        if not permissions.can(user, "approve"):
            st.caption(permissions.explain("approve"))
        _rows(to_approve, "appr", "You're all caught up", "Nothing is waiting for your approval.", cta="Review")
    with tabs[1]:
        _rows(mine, "mine", "No open drafts", "Claim a team from a company page to start one.")
    with tabs[2]:
        _rows(follow_ups, "fu", "No follow-ups due", "Sent emails show up here once they need a nudge.")
    with tabs[3]:
        if not permissions.can(user, "claim_team"):
            st.caption(permissions.explain("claim_team"))
        _rows(ready, "ready", "No unclaimed teams", "Add a company and the agent will find teams to pitch.")
