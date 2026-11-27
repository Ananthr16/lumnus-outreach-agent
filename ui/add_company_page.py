"""Screen 2: Add company. Only the name is required; the dedupe check runs as you type."""

from __future__ import annotations

import streamlit as st

from outreach import services
from outreach.keys import normalize_domain
from outreach.models import DuplicateCompany

from .common import current_user, get_db, go, providers, run_async


def render() -> None:
    user = current_user()
    db = get_db()
    st.title("Add company")
    st.caption("Only the name is required. We check for duplicates before any research (or money) is spent.")

    name = st.text_input("Company name", placeholder="e.g. Airbnb")
    matches = services.find_company_matches(db, name) if name.strip() else []
    for m in matches:
        with st.container(border=True):
            a, b = st.columns([5, 1])
            a.warning(f"This looks like **{m['name']}** ({m['domain']}), added {m['created_at'][:10]} ({m['why']}).")
            if b.button("Open it", key=f"open-{m['id']}"):
                go("company", company_id=m["id"])

    if name.strip() and st.session_state.get("_resolved_for") != name:
        st.session_state["_candidates"] = run_async(services.resolve_company(providers(), name))
        st.session_state["_resolved_for"] = name
    candidates = st.session_state.get("_candidates", []) if name.strip() else []

    domain = ""
    if len(candidates) > 1:
        labels = [f"{c.name} ({c.domain}) - {c.description}" for c in candidates]
        pick = st.radio("Which one do you mean? Research won't start until you pick.", labels, index=None)
        if pick:
            domain = candidates[labels.index(pick)].domain
    elif candidates:
        domain = candidates[0].domain
    domain = st.text_input("Web domain", value=domain, help="Used as the company's unique key.")

    with st.expander("Warm connection (optional)"):
        st.caption("Someone you know at this company. Their name is only used in a draft after you OK it.")
        warm = {
            "name": st.text_input("Their name"),
            "title": st.text_input("Their title or team"),
            "email": st.text_input("Their email (optional)"),
            "how_known": st.text_input("How you know them"),
            "region": st.text_input("Country code (e.g. US, GB)", max_chars=2),
            "seniority": st.selectbox("Seniority", ["", "ic", "manager", "director", "vp", "c_level", "founder"]),
        }

    blocked = not name.strip() or not domain.strip() or bool(
        [m for m in matches if m["why"] != "similar name"])
    if st.button("Add and start research", type="primary", disabled=blocked):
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
