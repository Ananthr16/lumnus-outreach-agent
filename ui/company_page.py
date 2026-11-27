"""Screen 3: Company page. Ranked team cards on the left, the company's outreach timeline on the right."""

from __future__ import annotations

import json

import streamlit as st

from outreach import permissions, services

from .common import act, badge, current_user, flash, get_db, go, providers, run_async, team_status


def pick_company(db, key: str = "company_id") -> dict | None:
    companies = db.all("SELECT * FROM companies ORDER BY name")
    if not companies:
        st.info("No companies yet.")
        if st.button("Add a company"):
            go("add")
        return None
    ids = [c["id"] for c in companies]
    current = st.session_state.get(key)
    idx = ids.index(current) if current in ids else 0
    cid = st.selectbox("Company", ids, index=idx, format_func=lambda i: next(c["name"] for c in companies if c["id"] == i))
    st.session_state[key] = cid
    return next(c for c in companies if c["id"] == cid)


def render() -> None:
    user = current_user()
    db = get_db()
    company = pick_company(db)
    if not company:
        return
    st.title(company["name"])
    flash()
    st.caption(f"{company['domain']} · Confidence: {company['confidence'] or 'not researched'} · "
               f"Status: {company['status']}")
    if company["warm_contact_note"]:
        st.markdown(f"Warm connection: {company['warm_contact_note']}")

    run = db.one("SELECT * FROM runs WHERE company_id = ? ORDER BY id DESC LIMIT 1", (company["id"],))
    if run and run["status"] == "failed":
        st.error(f"Research failed at **{run['failed_step']}**: {run['error']}. No drafts were made from partial "
                 "research.")
    reason = permissions.explain("rerun_research") if not permissions.can(user, "rerun_research") else None
    label = "Retry research" if run and run["status"] == "failed" else "Re-run research"
    if st.button(label, disabled=bool(reason), help=reason):
        job = act(services.queue_research, db, user, company["id"])
        if job:
            with st.spinner("Researching..."):
                try:
                    run_async(services.process_job(db, providers(), job))
                except Exception as exc:
                    st.error(str(exc))
            st.rerun()

    active = db.scalar("SELECT COUNT(DISTINCT d.team_id) FROM drafts d JOIN teams t ON t.id = d.team_id WHERE "
                       "t.company_id = ? AND d.state IN ('awaiting_approval','approved','gmail_draft','sent',"
                       "'replied')", (company["id"],))
    st.markdown(f"**Active:** {active} team{'s' if active != 1 else ''} · cap "
                f"{db.rule('new_teams_per_company_per_week')} new team per week")

    left, right = st.columns([3, 2])
    with left:
        st.subheader("Teams")
        show_weak = st.toggle("Show weak ideas", help=f"Teams with fewer than {db.rule('min_signals_to_show_team')} "
                                                     "signals are hidden by default.")
        teams = db.all("SELECT t.*, p.name AS claimer, (SELECT COUNT(*) FROM signals s WHERE s.team_id = t.id) "
                       "AS n_signals FROM teams t LEFT JOIN profiles p ON p.id = t.claimed_by WHERE t.company_id = ? "
                       "ORDER BY t.score DESC", (company["id"],))
        for t in teams:
            status, draft = team_status(db, t)
            if status == "Weak idea" and not show_weak:
                continue
            with st.container(border=True):
                a, b = st.columns([4, 1])
                a.markdown(f"#### {t['name']}")
                a.caption(f"{t['function'] or ''} · {t['n_signals']} signals · {t['rationale'] or ''}")
                b.metric("Score", f"{t['score']:.0f}" if t["score"] is not None else "-")
                st.markdown(badge(status) + (f" · owner {t['claimer']}" if t["claimer"] else ""))
                if draft:
                    st.markdown(f"**Project:** {draft['project_title']}  \n{draft['project_summary']}")
                dups = services.similar_teams(db, t["id"])
                if dups:
                    st.warning("Possible duplicate of: " + ", ".join(d["name"] for d in dups))
                c1, c2 = st.columns(2)
                if draft and status == "Ready":
                    why = permissions.explain("claim_team") if not permissions.can(user, "claim_team") else None
                    if c1.button("Claim this team", key=f"claim-{t['id']}", disabled=bool(why), help=why):
                        if act(services.claim_team, db, user, t["id"], success=f"You own {t['name']} now."):
                            go("draft", draft_id=draft["id"])
                if draft and c2.button("Open draft", key=f"open-{t['id']}"):
                    go("draft", draft_id=draft["id"])

    with right:
        st.subheader("Timeline")
        events = db.all("SELECT l.*, t.name AS team, p.name AS who FROM outreach_log l LEFT JOIN teams t ON "
                        "t.id = l.team_id LEFT JOIN profiles p ON p.id = l.by_user WHERE l.company_id = ? "
                        "ORDER BY l.at DESC", (company["id"],))
        if not events:
            st.caption("No outreach yet.")
        for e in events:
            st.markdown(f"`{e['at'][:16].replace('T', ' ')}` **{e['event'].replace('_', ' ')}** · {e['team'] or ''} "
                        f"· {e['who'] or 'system'}" + (f"  \n_{e['reason']}_" if e["reason"] else ""))
        with st.expander("Log a contact made outside the tool"):
            team_ids = [t["id"] for t in teams]
            if team_ids:
                tid = st.selectbox("Team", team_ids, format_func=lambda i: next(t["name"] for t in teams if t["id"] == i))
                note = st.text_input("Who was contacted, how, and when")
                if st.button("Log it"):
                    if act(services.log_outside_contact, db, user, tid, note, success="Logged."):
                        st.rerun()

        st.subheader("Evidence")
        for s in db.all("SELECT s.*, t.name AS team FROM signals s LEFT JOIN teams t ON t.id = s.team_id "
                        "WHERE s.company_id = ? ORDER BY s.published_at DESC", (company["id"],)):
            st.markdown(f"- [{s['title']}]({s['url']}) · {s['kind'].replace('_', ' ')} · {s['published_at'] or ''} "
                        f"· {s['team'] or 'unassigned'}  \n  > {s['quote']}")

        if run:
            with st.expander("Last run: time and cost"):
                st.caption(f"{run['provider_mode']} providers · {run['status']} · ${run['cost_usd']:.4f} "
                           f"(estimated) · {run['tokens_in']} in / {run['tokens_out']} out tokens")
                st.dataframe(json.loads(run["steps"]), hide_index=True)
