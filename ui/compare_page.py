"""Screen 4: Compare teams. One column per team, one row per score part, with the reason under each number."""

from __future__ import annotations

import json

import streamlit as st

from .common import current_user, get_db, go, team_status
from .company_page import company_meta, pick_company
from .theme import bar, empty, esc, html_block, page_header, project_block, score_tile, status_pill

PARTS = [("evidence", "Evidence"), ("fit", "Fit with our services"), ("recency", "Recency"),
         ("diversity", "Source diversity"), ("warm", "Warm connection")]
PART_COLOR = {"evidence": "#3B5BDB", "fit": "#0F8A8A", "recency": "#7A4CE0", "diversity": "#C2410C", "warm": "#15803D"}


def render() -> None:
    current_user()
    db = get_db()
    head, side = st.columns([3, 1.2], vertical_alignment="bottom")
    with side:
        company = pick_company(db)
    if not company:
        return
    with head:
        page_header(f"Compare teams at {company['name']}", "How each team's score is built, and why.",
                    eyebrow="Compare", meta=company_meta(db, company))
    teams = db.all("SELECT * FROM teams WHERE company_id = ? ORDER BY score DESC", (company["id"],))
    if not teams:
        empty("No teams yet", "Run research on this company first.")
        return

    legend = "".join(f'<span class="lx-chip"><span style="width:9px;height:9px;border-radius:3px;background:'
                     f'{PART_COLOR[k]}"></span>{esc(label)}</span>' for k, label in PARTS)
    html_block(f'<div class="lx-meta" style="margin:0.6rem 0 1rem 0">{legend}</div>')

    per_row = 3
    for start in range(0, len(teams), per_row):
        cols = st.columns(per_row, gap="medium")
        for col, (rank, t) in zip(cols, enumerate(teams[start:start + per_row], start=start + 1)):
            parts = json.loads(t["score_breakdown"] or "{}")
            status, draft = team_status(db, t)
            with col, st.container(key=f"card-cmp-{t['id']}", height="stretch"):
                rows = []
                for key, label in PARTS:
                    p = parts.get(key, {})
                    score, mx = p.get("score", 0), p.get("max", 0)
                    rows.append(f'<div style="margin-top:0.85rem"><div style="display:flex;justify-content:space-between;'
                                f'font-size:0.85rem"><span style="font-weight:600;color:#1B2337">{esc(label)}</span>'
                                f'<span style="color:#667089"><b style="color:#1B2337">{esc(score)}</b> / {esc(mx or "-")}'
                                f'</span></div>{bar(score, mx or 1, PART_COLOR[key])}'
                                f'<div class="lx-faint" style="line-height:1.45">{esc(p.get("reason", ""))}</div></div>')
                html_block(
                    f'<div class="lx-row" style="align-items:flex-start">{score_tile(t["score"])}<div class="grow">'
                    f'<div class="lx-faint">Rank #{rank}</div><div class="lx-cardtitle">{esc(t["name"])}</div>'
                    f'<div style="margin-top:0.35rem">{status_pill(status)}</div></div></div>'
                    + "".join(rows)
                    + (project_block(draft["project_title"], None) if draft else ""))
                if draft and st.button("Open draft", key=f"cmp-open-{t['id']}", type="tertiary",
                                       icon=":material/arrow_forward:"):
                    go("draft", draft_id=draft["id"])
