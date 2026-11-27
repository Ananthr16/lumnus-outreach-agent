"""Screen 2: Add company. Only the name is required; the dedupe check runs as you type."""

from __future__ import annotations

import streamlit as st

from outreach import services
from outreach.keys import normalize_domain
from outreach.models import DuplicateCompany

from .common import current_user, get_db, go, providers, run_async
from .theme import avatar, callout, esc, html_block, page_header, section

SENIORITY = ["", "ic", "manager", "director", "vp", "c_level", "founder"]
SENIORITY_LABEL = {"": "Not sure", "ic": "Individual contributor", "manager": "Manager", "director": "Director",
                   "vp": "VP", "c_level": "C-level", "founder": "Founder"}


def render() -> None:
    user = current_user()
    db = get_db()
    page_header("Add a company", "Only the name is required. We check for duplicates before any research "
                "(or money) is spent.", eyebrow="New research")

    main, side = st.columns([1.75, 1], gap="large")
    with main:
        with st.container(key="card-add-company"):
            section("Company")
            name = st.text_input("Company name", placeholder="e.g. Airbnb")
            matches = services.find_company_matches(db, name) if name.strip() else []
            for m in matches:
                a, b = st.columns([5, 1.2], vertical_alignment="center")
                with a:
                    callout(f"<b>Already here:</b> {esc(m['name'])} ({esc(m['domain'])}), added "
                            f"{esc(m['created_at'][:10])}. Matched on {esc(m['why'])}.", tone="amber", icon="!")
                if b.button("Open it", key=f"open-{m['id']}", width="stretch"):
                    go("company", company_id=m["id"])

            if name.strip() and st.session_state.get("_resolved_for") != name:
                st.session_state["_candidates"] = run_async(services.resolve_company(providers(), name))
                st.session_state["_resolved_for"] = name
            candidates = st.session_state.get("_candidates", []) if name.strip() else []

            domain = ""
            if len(candidates) > 1:
                labels = [f"{c.name} ({c.domain}) - {c.description}" for c in candidates]
                pick = st.radio("Several companies match. Which one do you mean? Research won't start until "
                                "you pick.", labels, index=None)
                if pick:
                    domain = candidates[labels.index(pick)].domain
            elif candidates:
                domain = candidates[0].domain
            domain = st.text_input("Web domain", value=domain, placeholder="e.g. airbnb.com",
                                   help="Used as the company's unique key. Filled in for you when we recognise the name.")

        with st.container(key="card-add-warm"):
            section("Warm connection", "Optional")
            st.caption("Someone on the team knows a person here. Their name only goes into a draft after "
                       "that teammate says it's OK.")
            c1, c2 = st.columns(2)
            warm = {
                "name": c1.text_input("Their name"),
                "title": c2.text_input("Their title or team"),
                "email": c1.text_input("Their email", placeholder="optional"),
                "how_known": c2.text_input("How you know them", placeholder="e.g. former classmate"),
            }
            c3, c4 = st.columns(2)
            warm["region"] = c3.text_input("Country code", max_chars=2, placeholder="US, GB, ...")
            warm["seniority"] = c4.selectbox("Seniority", SENIORITY, format_func=SENIORITY_LABEL.get)

        blocked = not name.strip() or not domain.strip() or bool(
            [m for m in matches if m["why"] != "similar name"])
        go_clicked = st.button("Add and start research", type="primary", disabled=blocked,
                               icon=":material/travel_explore:")

    with side:
        with st.container(key="cardflat-add-help"):
            section("What happens next")
            html_block('<ol class="lx-steps">'
                       "<li><span><b>Duplicate check.</b> We stop if a teammate already added it.</span></li>"
                       "<li><span><b>Research.</b> Job posts, news and filings are collected, about 30 seconds.</span></li>"
                       "<li><span><b>Ranked teams.</b> Each team gets a score, a proposed project and a draft pitch.</span></li>"
                       "<li><span><b>You review.</b> Nothing is sent without a person approving it.</span></li>"
                       "</ol>")
        recent = db.all("SELECT id, name, domain, created_at FROM companies ORDER BY created_at DESC LIMIT 5")
        if recent:
            with st.container(key="cardflat-add-recent"):
                section("Recently added")
                for c in recent:
                    a, b = st.columns([4, 1.4], vertical_alignment="center")
                    with a:
                        html_block(f'<div class="lx-row">{avatar(c["name"], 28)}<div class="grow"><div class="t" '
                                   f'style="font-size:0.9rem">{esc(c["name"])}</div><div class="lx-faint">'
                                   f'{esc(c["domain"])}</div></div></div>')
                    if b.button("Open", key=f"recent-{c['id']}", type="tertiary"):
                        go("company", company_id=c["id"])

    if go_clicked:
        try:
            cid = services.add_company(db, user, name, normalize_domain(domain),
                                       warm=warm if warm["name"].strip() else None)
        except DuplicateCompany as exc:
            st.error(str(exc))
            return
        except services.ActionError as exc:
            st.error(str(exc))
            return
        job = services.queue_research(db, user, cid)
        with st.status("Researching...", expanded=True) as status:
            def progress(step: str, msg: str) -> None:
                status.write(f"**{step}**: {msg}")
            try:
                run_async(services.process_job(db, providers(), job, progress))
                status.update(label="Research done", state="complete")
            except Exception as exc:  # shown on the company page with a Retry button
                status.update(label=f"Research failed: {exc}", state="error")
        go("company", company_id=cid)
