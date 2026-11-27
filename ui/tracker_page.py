"""Screen 6: Tracker. A board by state, plus a filterable table."""

from __future__ import annotations

import pandas as pd
import streamlit as st

from outreach.models import TRACKER_COLUMNS

from .common import current_user, get_db, go, team_status


def render() -> None:
    current_user()
    db = get_db()
    st.title("Tracker")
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
        st.info("Nothing to track yet.")
        return
    df = pd.DataFrame(rows)

    f1, f2, f3 = st.columns(3)
    comp = f1.multiselect("Company", sorted(df["company"].unique()))
    owner = f2.multiselect("Owner", sorted(o for o in df["owner"].unique() if o))
    status = f3.multiselect("Status", [c for c in TRACKER_COLUMNS if c in set(df["status"])])
    if comp:
        df = df[df["company"].isin(comp)]
    if owner:
        df = df[df["owner"].isin(owner)]
    if status:
        df = df[df["status"].isin(status)]

    board, table = st.tabs(["Board", "Table"])
    with board:
        present = [c for c in TRACKER_COLUMNS if c in set(df["status"])]
        cols = st.columns(max(1, len(present)))
        for col, state in zip(cols, present):
            with col:
                st.markdown(f"**{state}**")
                for r in df[df["status"] == state].to_dict("records"):
                    with st.container(border=True):
                        st.markdown(f"**{r['company']}**  \n{r['team']}")
                        st.caption(r["owner"] or "")
                        if r["draft_id"] and st.button("Open", key=f"trk-{r['draft_id']}"):
                            go("draft", draft_id=int(r["draft_id"]))
    with table:
        st.dataframe(df.drop(columns=["draft_id"]), hide_index=True, use_container_width=True)
