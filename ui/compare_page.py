"""Screen 4: Compare teams. One column per team, one row per score part, with the reason under each number."""

from __future__ import annotations

import json

import streamlit as st

from .common import current_user, get_db, team_status
from .company_page import pick_company

PARTS = [("evidence", "Evidence"), ("fit", "Fit with our services"), ("recency", "Recency"),
         ("diversity", "Source diversity"), ("warm", "Warm connection")]


def render() -> None:
    current_user()
    db = get_db()
    company = pick_company(db)
    if not company:
        return
    st.title(f"Compare teams at {company['name']}")
    teams = db.all("SELECT * FROM teams WHERE company_id = ? ORDER BY score DESC", (company["id"],))
    if not teams:
        st.info("No teams yet. Run research first.")
        return
    cols = st.columns(len(teams))
    for col, t in zip(cols, teams):
        parts = json.loads(t["score_breakdown"] or "{}")
        status, draft = team_status(db, t)
        with col, st.container(border=True):
            st.markdown(f"**{t['name']}**")
            st.metric("Total", f"{t['score']:.0f} / 100" if t["score"] is not None else "-")
            st.caption(status)
            for key, label in PARTS:
                p = parts.get(key, {})
                st.markdown(f"{label}: **{p.get('score', 0)}** / {p.get('max', '-')}")
                st.caption(p.get("reason", ""))
            if draft:
                st.markdown(f"_Project:_ {draft['project_title']}")
