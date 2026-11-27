"""Screen 7: Admin. Users and roles, do-not-contact, service catalog, rules, and run costs."""

from __future__ import annotations

import json
import uuid

import pandas as pd
import streamlit as st

from outreach import permissions, services
from outreach.config import DEFAULT_RULES
from outreach.models import Role

from .common import act, current_user, flash, get_db


def render() -> None:
    user = current_user()
    db = get_db()
    st.title("Admin")
    flash()
    is_admin = permissions.can(user, "manage_settings")
    if not is_admin:
        st.caption(permissions.explain("manage_settings") + " Anyone can add to the do-not-contact list.")

    users_t, dnc_t, cat_t, rules_t, runs_t = st.tabs(["Users and roles", "Do not contact", "Service catalog",
                                                      "Rules", "Runs and cost"])
    with users_t:
        roles = [r.value for r in Role]
        for u in services.list_users(db):
            a, b = st.columns([3, 2])
            a.markdown(f"**{u.name}** · {u.email}")
            new = b.selectbox("Role", roles, index=roles.index(u.role.value), key=f"role-{u.id}",
                              disabled=not is_admin, label_visibility="collapsed")
            if new != u.role.value:
                if act(services.set_role, db, user, u.id, new, success=f"{u.name} is now {new}."):
                    st.rerun()
        if is_admin:
            with st.form("add-user", clear_on_submit=True):
                st.markdown("Add a user")
                n, e = st.text_input("Name"), st.text_input("Email")
                r = st.selectbox("Role", roles)
                if st.form_submit_button("Add") and n and e:
                    if act(services.add_user, db, user, user_id=str(uuid.uuid4()), name=n, email=e, role=r,
                           success="User added."):
                        st.rerun()

    with dnc_t:
        rows = db.all("SELECT d.*, p.name AS who FROM do_not_contact d LEFT JOIN profiles p ON p.id = d.added_by "
                      "ORDER BY d.created_at DESC")
        can_remove = permissions.can(user, "dnc_remove")
        for r in rows:
            a, b = st.columns([5, 1])
            a.markdown(f"**{r['email'] or r['domain']}** · {r['reason']} · added by {r['who'] or '?'} "
                       f"on {r['created_at'][:10]}")
            if b.button("Remove", key=f"dnc-{r['id']}", disabled=not can_remove,
                        help=None if can_remove else permissions.explain("dnc_remove")):
                if act(services.remove_dnc, db, user, r["id"], success="Removed."):
                    st.rerun()
        if not rows:
            st.caption("The list is empty.")
        with st.form("dnc", clear_on_submit=True):
            e = st.text_input("Email")
            dmn = st.text_input("Or a whole domain")
            why = st.text_input("Reason")
            if st.form_submit_button("Add to do-not-contact"):
                if act(services.add_dnc, db, user, email=e, domain=dmn, reason=why, success="Added."):
                    st.rerun()

    with cat_t:
        st.caption("The services the agent matches teams against. Keywords are comma-separated.")
        cat = pd.DataFrame([{"name": c["name"], "keywords": ", ".join(c["keywords"])} for c in db.catalog()])
        edited = st.data_editor(cat, num_rows="dynamic", disabled=not is_admin, hide_index=True,
                                use_container_width=True)
        if is_admin and st.button("Save catalog"):
            new = [{"name": r["name"], "keywords": [k.strip().lower() for k in str(r["keywords"]).split(",") if k.strip()]}
                   for r in edited.to_dict("records") if r.get("name")]
            if act(services.set_catalog, db, user, new, success="Catalog saved."):
                st.rerun()

    with rules_t:
        for key in DEFAULT_RULES:
            val = st.number_input(key.replace("_", " ").capitalize(), value=db.rule(key), min_value=0, step=1,
                                  disabled=not is_admin, key=f"rule-{key}")
            if is_admin and val != db.rule(key):
                act(services.set_rule, db, user, key, int(val), success="Rule saved.")
                st.rerun()

    with runs_t:
        if permissions.can(user, "see_all_runs"):
            runs = db.all("SELECT r.id, c.name AS company, r.provider_mode, r.status, r.failed_step, r.cost_usd, "
                          "r.tokens_in, r.tokens_out, r.started_at, r.finished_at, r.steps FROM runs r JOIN companies "
                          "c ON c.id = r.company_id ORDER BY r.id DESC")
        else:
            runs = db.all("SELECT r.id, c.name AS company, r.provider_mode, r.status, r.failed_step, r.cost_usd, "
                          "r.tokens_in, r.tokens_out, r.started_at, r.finished_at, r.steps FROM runs r JOIN companies "
                          "c ON c.id = r.company_id WHERE r.started_by = ? ORDER BY r.id DESC", (user.id,))
        if not runs:
            st.caption("No runs to show.")
        else:
            for r in runs:
                steps = json.loads(r.pop("steps"))
                r["seconds"] = round(sum(s["seconds"] for s in steps), 2)
            st.dataframe(runs, hide_index=True, use_container_width=True)
            st.caption("Mock runs show estimated cost from token counts. Live runs will record real usage.")
