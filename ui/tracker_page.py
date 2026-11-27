"""Screen 6: Tracker. A board by state, plus a filterable table."""

from __future__ import annotations

import pandas as pd
import streamlit as st

from outreach.models import TRACKER_COLUMNS

from .common import current_user, get_db, go, team_status
from .theme import STATE_TONE, TONES, avatar, empty, esc, html_block, kpis, page_header

FUNNEL = [("In progress", {"Ready", "Claimed", "Changes requested"}),
          ("In review", {"Awaiting approval"}),
          ("Ready to send", {"Approved", "Gmail draft"}),
          ("Sent", {"Sent", "Replied", "No reply", "Opted out"}),
          ("Replied", {"Replied"})]


def render() -> None:
    current_user()
    db = get_db()
    page_header("Tracker", "Every team the agent found, from first idea to reply.", eyebrow="Pipeline")
    rows = []
    for t in db.all("SELECT t.*, c.name AS company, p.name AS owner FROM teams t JOIN companies c ON "
                    "c.id = t.company_id LEFT JOIN profiles p ON p.id = t.claimed_by ORDER BY c.name, t.score DESC"):
        status, draft = team_status(db, t)
        if status == "Weak idea":
            continue
        last = db.scalar("SELECT MAX(at) FROM outreach_log WHERE team_id = ?", (t["id"],))
        rows.append({"company": t["company"], "team": t["name"], "status": status,
                     "owner": t["owner"] or ("Unowned" if status not in ("Ready",) else ""),
                     "score": t["score"], "project": draft["project_title"] if draft else "",
                     "last activity": (last or "")[:10], "draft_id": draft["id"] if draft else None})
    if not rows:
        empty("Nothing to track yet", "Add a company and its teams will show up here.")
        return
    df = pd.DataFrame(rows)

    kpis([(label, int(df["status"].isin(states).sum()), None) for label, states in FUNNEL])

    with st.container(key="cardflat-filters"):
        f1, f2, f3 = st.columns(3)
        comp = f1.multiselect("Company", sorted(df["company"].unique()), placeholder="All companies")
        owner = f2.multiselect("Owner", sorted(o for o in df["owner"].unique() if o), placeholder="Anyone")
        status = f3.multiselect("Status", [c for c in TRACKER_COLUMNS if c in set(df["status"])],
                                placeholder="Any status")
    if comp:
        df = df[df["company"].isin(comp)]
    if owner:
        df = df[df["owner"].isin(owner)]
    if status:
        df = df[df["status"].isin(status)]

    board, table = st.tabs(["Board", "Table"])
    with board:
        present = [c for c in TRACKER_COLUMNS if c in set(df["status"])]
        if not present:
            empty("No teams match these filters")
        cols = st.columns(max(4, len(present)), gap="small")
        for col, state in zip(cols, present):
            items = df[df["status"] == state].to_dict("records")
            bg, fg = TONES[STATE_TONE.get(state, "gray")]
            with col:
                html_block(f'<div class="lx-colhead"><span style="display:flex;gap:0.4rem;align-items:center">'
                           f'<span style="width:8px;height:8px;border-radius:50%;background:{fg}"></span>{esc(state)}'
                           f'</span><span class="c">{len(items)}</span></div>')
                for r in items:
                    with st.container(key=f"cardhover-trk-{state}-{r['team']}-{r['company']}".replace(" ", "_")):
                        owner_html = (f'<div style="display:flex;gap:0.35rem;align-items:center;margin-top:0.5rem">'
                                      f'{avatar(r["owner"], 20, round_=True)}<span class="lx-faint">{esc(r["owner"])}'
                                      f'</span></div>') if r["owner"] else ""
                        html_block(f'<div class="lx-faint" style="font-weight:600;color:{fg}">{esc(r["company"])}</div>'
                                   f'<div style="font-weight:600;font-size:0.9rem;color:#1B2337;line-height:1.35">'
                                   f'{esc(r["team"])}</div>{owner_html}')
                        if r["draft_id"] and st.button("Open", key=f"trk-{r['draft_id']}", type="tertiary",
                                                       icon=":material/arrow_forward:"):
                            go("draft", draft_id=int(r["draft_id"]))
    with table:
        st.dataframe(
            df.drop(columns=["draft_id"]), hide_index=True, width="stretch",
            column_config={
                "company": st.column_config.TextColumn("Company"),
                "team": st.column_config.TextColumn("Team", width="medium"),
                "status": st.column_config.TextColumn("Status"),
                "owner": st.column_config.TextColumn("Owner"),
                "score": st.column_config.ProgressColumn("Score", min_value=0, max_value=100, format="%d"),
                "project": st.column_config.TextColumn("Proposed project", width="large"),
                "last activity": st.column_config.TextColumn("Last activity"),
            })
