"""Screen 3: Company page. Ranked team cards on the left; evidence, timeline and run cost on the right."""

from __future__ import annotations

import json

import streamlit as st

from outreach import permissions, services

from .common import act, current_user, flash, get_db, go, providers, run_async, team_status
from .theme import (callout, chip, empty, esc, fmt_time, html_block, page_header, pill, project_block, score_tile,
                    section, status_pill)

KIND_TONE = {"job_post": "blue", "press": "violet", "filing": "teal", "news": "amber"}


def pick_company(db, key: str = "company_id") -> dict | None:
    """Company switcher. Call it inside the column where it should appear."""
    companies = db.all("SELECT * FROM companies ORDER BY name")
    if not companies:
        empty("No companies yet", "Add a company and the agent will research it.")
        if st.button("Add a company", type="primary"):
            go("add")
        return None
    ids = [c["id"] for c in companies]
    current = st.session_state.get(key)
    idx = ids.index(current) if current in ids else 0
    cid = st.selectbox("Switch company", ids, index=idx,
                       format_func=lambda i: next(c["name"] for c in companies if c["id"] == i))
    st.session_state[key] = cid
    return next(c for c in companies if c["id"] == cid)


def company_meta(db, company: dict) -> list[str]:
    conf = company["confidence"] or "not researched"
    tone = {"High": "green", "Medium": "amber", "Low": "red"}.get(conf, "gray")
    meta = [chip(company["domain"]), pill(f"Confidence: {conf}", tone),
            chip("Status", (company["status"] or "").replace("_", " "))]
    n_teams = db.scalar("SELECT COUNT(*) FROM teams WHERE company_id = ?", (company["id"],))
    meta.append(chip("Teams found", n_teams))
    return meta


def render() -> None:
    user = current_user()
    db = get_db()

    head, side = st.columns([3, 1.2], vertical_alignment="bottom")
    with side:
        company = pick_company(db)
    if not company:
        return
    with head:
        page_header(company["name"], eyebrow="Company", icon_name=company["name"], meta=company_meta(db, company))
    run = db.one("SELECT * FROM runs WHERE company_id = ? ORDER BY id DESC LIMIT 1", (company["id"],))
    with side:
        reason = permissions.explain("rerun_research") if not permissions.can(user, "rerun_research") else None
        label = "Retry research" if run and run["status"] == "failed" else "Re-run research"
        if st.button(label, disabled=bool(reason), help=reason, icon=":material/refresh:", width="stretch"):
            job = act(services.queue_research, db, user, company["id"])
            if job:
                with st.spinner("Researching..."):
                    try:
                        run_async(services.process_job(db, providers(), job))
                    except Exception as exc:
                        st.error(str(exc))
                st.rerun()
    flash()

    if company["warm_contact_note"]:
        callout(f"<b>Warm connection:</b> {esc(company['warm_contact_note'])}", tone="green", icon="★")

    if run and run["status"] == "failed":
        st.error(f"Research failed at **{run['failed_step']}**: {run['error']}. No drafts were made from partial "
                 "research.")

    active = db.scalar("SELECT COUNT(DISTINCT d.team_id) FROM drafts d JOIN teams t ON t.id = d.team_id WHERE "
                       "t.company_id = ? AND d.state IN ('awaiting_approval','approved','gmail_draft','sent',"
                       "'replied')", (company["id"],))
    st.space("small")
    left, right = st.columns([1.55, 1], gap="large")
    with left:
        t1, t2 = st.columns([2.6, 1.4], vertical_alignment="center")
        with t1:
            section("Teams to pitch", f"{active} active · cap {db.rule('new_teams_per_company_per_week')} new per week")
        show_weak = t2.toggle("Show weak ideas", help=f"Teams with fewer than {db.rule('min_signals_to_show_team')} "
                                                       "signals are hidden by default.")

        teams = db.all("SELECT t.*, p.name AS claimer, (SELECT COUNT(*) FROM signals s WHERE s.team_id = t.id) "
                       "AS n_signals FROM teams t LEFT JOIN profiles p ON p.id = t.claimed_by WHERE t.company_id = ? "
                       "ORDER BY t.score DESC", (company["id"],))
        shown = 0
        for rank, t in enumerate(teams, start=1):
            status, draft = team_status(db, t)
            if status == "Weak idea" and not show_weak:
                continue
            shown += 1
            _team_card(db, user, t, rank, status, draft)
        if not shown:
            empty("No strong teams yet", "Turn on weak ideas or re-run research.")

    with right:
        events = db.all("SELECT l.*, t.name AS team, p.name AS who FROM outreach_log l LEFT JOIN teams t ON "
                        "t.id = l.team_id LEFT JOIN profiles p ON p.id = l.by_user WHERE l.company_id = ? "
                        "ORDER BY l.at DESC", (company["id"],))
        signals = db.all("SELECT s.*, t.name AS team FROM signals s LEFT JOIN teams t ON t.id = s.team_id "
                         "WHERE s.company_id = ? ORDER BY s.published_at DESC", (company["id"],))
        ev_t, tl_t, run_t = st.tabs([f"Evidence · {len(signals)}", f"Timeline · {len(events)}", "Last run"])
        with ev_t, st.container(key="card-evidence"):
            if not signals:
                st.caption("No evidence collected yet.")
            items = []
            for s in signals:
                kind = (s["kind"] or "").replace("_", " ")
                items.append(
                    f'<div class="lx-evidence"><div style="display:flex;gap:0.4rem;align-items:center;'
                    f'margin-bottom:0.2rem">{pill(kind, KIND_TONE.get(s["kind"], "gray"), dot=False)}'
                    f'<span class="lx-faint">{esc(s["published_at"] or "")} · {esc(s["team"] or "unassigned")}</span>'
                    f'</div><a href="{esc(s["url"])}" target="_blank">{esc(s["title"])}</a>'
                    f'<div class="q">{esc(s["quote"])}</div></div>')
            html_block("".join(items))
        with tl_t, st.container(key="card-timeline"):
            if not events:
                st.caption("No outreach yet.")
            else:
                rows = [f'<div class="lx-tl"><div class="e">{esc(e["event"].replace("_", " "))}</div>'
                        f'<div class="w">{esc(e["team"] or "")} · {esc(e["who"] or "system")} · {esc(fmt_time(e["at"]))}'
                        f'</div>' + (f'<div class="w"><i>{esc(e["reason"])}</i></div>' if e["reason"] else "")
                        + "</div>" for e in events]
                html_block(f'<div class="lx-timeline">{"".join(rows)}</div>')
            with st.expander("Log a contact made outside the tool"):
                team_ids = [t["id"] for t in teams]
                if team_ids:
                    tid = st.selectbox("Team", team_ids,
                                       format_func=lambda i: next(t["name"] for t in teams if t["id"] == i))
                    note = st.text_input("Who was contacted, how, and when")
                    if st.button("Log it"):
                        if act(services.log_outside_contact, db, user, tid, note, success="Logged."):
                            st.rerun()
        with run_t, st.container(key="card-run"):
            if not run:
                st.caption("No research run yet.")
            else:
                html_block('<div class="lx-meta" style="margin-top:0">'
                           + chip("Providers", run["provider_mode"]) + status_pill(run["status"].capitalize())
                           + chip("Est. cost", f"${run['cost_usd']:.4f}")
                           + chip("Tokens", f"{run['tokens_in']} in / {run['tokens_out']} out") + "</div>")
                st.dataframe(json.loads(run["steps"]), hide_index=True, width="stretch")


def _team_card(db, user, t: dict, rank: int, status: str, draft: dict | None) -> None:
    with st.container(key=f"cardhover-team-{t['id']}"):
        meta = [status_pill(status), chip(f"#{rank}")]
        if t["function"]:
            meta.append(chip(t["function"]))
        meta.append(chip("Signals", t["n_signals"]))
        if t["claimer"]:
            meta.append(chip("Owner", t["claimer"]))
        html_block(
            f'<div class="lx-row" style="align-items:flex-start">{score_tile(t["score"])}<div class="grow">'
            f'<div class="lx-cardtitle">{esc(t["name"])}</div>'
            f'<div class="lx-meta" style="margin-top:0.4rem">{"".join(meta)}</div>'
            + (f'<div class="lx-muted" style="margin-top:0.5rem">{esc(t["rationale"])}</div>' if t["rationale"] else "")
            + "</div></div>"
            + (project_block(draft["project_title"], draft["project_summary"]) if draft else ""))
        dups = services.similar_teams(db, t["id"])
        if dups:
            callout("Possible duplicate of: " + esc(", ".join(d["name"] for d in dups)), tone="amber", icon="!")
        if draft:
            st.space("small")
            with st.container(horizontal=True):
                if status == "Ready":
                    why = permissions.explain("claim_team") if not permissions.can(user, "claim_team") else None
                    if st.button("Claim this team", key=f"claim-{t['id']}", disabled=bool(why), help=why,
                                 type="primary", icon=":material/flag:"):
                        if act(services.claim_team, db, user, t["id"], success=f"You own {t['name']} now."):
                            go("draft", draft_id=draft["id"])
                    if st.button("Preview draft", key=f"open-{t['id']}"):
                        go("draft", draft_id=draft["id"])
                elif st.button("Open draft", key=f"open-{t['id']}", icon=":material/arrow_forward:"):
                    go("draft", draft_id=draft["id"])
