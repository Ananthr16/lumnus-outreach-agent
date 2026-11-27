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
from .theme import avatar, callout, esc, html_block, page_header, pill, section

ROLE_TONE = {"member": "gray", "consultant": "blue", "approver": "green", "admin": "violet"}
RULE_HELP = {
    "team_cooldown_days": "Days before the same team can be pitched again.",
    "approval_expiry_days": "An approved draft left unsent this long goes back for approval.",
    "claim_expiry_days": "A claimed team with no activity this long is released.",
    "follow_up_after_days": "When a sent email shows up under Follow-ups.",
    "max_follow_ups": "Follow-ups allowed per first email.",
    "new_teams_per_company_per_week": "New teams that can be pitched at one company each week.",
    "min_signals_to_show_team": "Teams with fewer signals are hidden as weak ideas.",
    "stale_source_months": "Evidence older than this is flagged as stale.",
}


def render() -> None:
    user = current_user()
    db = get_db()
    page_header("Admin", "People, guardrails and what research costs.", eyebrow="Settings")
    flash()
    is_admin = permissions.can(user, "manage_settings")
    if not is_admin:
        callout(esc(permissions.explain("manage_settings") + " Anyone can add to the do-not-contact list."),
                tone="blue", icon="i")
        st.space("small")

    users_t, dnc_t, cat_t, rules_t, runs_t = st.tabs(["Users and roles", "Do not contact", "Service catalog",
                                                      "Rules", "Runs and cost"])
    with users_t:
        roles = [r.value for r in Role]
        with st.container(key="card-users"):
            for u in services.list_users(db):
                a, b = st.columns([4, 1.6], vertical_alignment="center")
                role_pill = pill(u.role.value.capitalize(), ROLE_TONE.get(u.role.value, "gray"), dot=False)
                with a:
                    html_block(f'<div class="lx-row">{avatar(u.name, 34, round_=True)}<div class="grow">'
                               f'<div class="t">{esc(u.name)} {role_pill}</div>'
                               f'<div class="s">{esc(u.email)}</div></div></div>')
                new = b.selectbox("Role", roles, index=roles.index(u.role.value), key=f"role-{u.id}",
                                  disabled=not is_admin, label_visibility="collapsed", format_func=str.capitalize)
                if new != u.role.value:
                    if act(services.set_role, db, user, u.id, new, success=f"{u.name} is now {new}."):
                        st.rerun()
        if is_admin:
            with st.form("add-user", clear_on_submit=True):
                section("Add a user")
                c1, c2, c3 = st.columns([2, 2, 1.3])
                n, e = c1.text_input("Name"), c2.text_input("Email")
                r = c3.selectbox("Role", roles, format_func=str.capitalize)
                if st.form_submit_button("Add user", type="primary") and n and e:
                    if act(services.add_user, db, user, user_id=str(uuid.uuid4()), name=n, email=e, role=r,
                           success="User added."):
                        st.rerun()

    with dnc_t:
        rows = db.all("SELECT d.*, p.name AS who FROM do_not_contact d LEFT JOIN profiles p ON p.id = d.added_by "
                      "ORDER BY d.created_at DESC")
        can_remove = permissions.can(user, "dnc_remove")
        with st.container(key="card-dnc"):
            section("Do not contact", f"{len(rows)} entries")
            for r in rows:
                a, b = st.columns([5, 1], vertical_alignment="center")
                with a:
                    html_block(f'<div class="t" style="font-weight:600">{esc(r["email"] or r["domain"])} '
                               f'{pill("domain" if r["domain"] and not r["email"] else "email", "red", dot=False)}</div>'
                               f'<div class="lx-faint">{esc(r["reason"])} · added by {esc(r["who"] or "?")} on '
                               f'{esc(r["created_at"][:10])}</div>')
                if b.button("Remove", key=f"dnc-{r['id']}", disabled=not can_remove, type="tertiary",
                            help=None if can_remove else permissions.explain("dnc_remove")):
                    if act(services.remove_dnc, db, user, r["id"], success="Removed."):
                        st.rerun()
            if not rows:
                st.caption("The list is empty.")
        with st.form("dnc", clear_on_submit=True):
            section("Add to the list")
            c1, c2 = st.columns(2)
            e = c1.text_input("Email")
            dmn = c2.text_input("Or a whole domain")
            why = st.text_input("Reason")
            if st.form_submit_button("Add to do-not-contact", type="primary"):
                if act(services.add_dnc, db, user, email=e, domain=dmn, reason=why, success="Added."):
                    st.rerun()

    with cat_t:
        section("Service catalog", "Comma-separated keywords")
        st.caption("The services the agent matches teams against.")
        cat = pd.DataFrame([{"name": c["name"], "keywords": ", ".join(c["keywords"])} for c in db.catalog()])
        edited = st.data_editor(cat, num_rows="dynamic", disabled=not is_admin, hide_index=True, width="stretch",
                                column_config={"name": st.column_config.TextColumn("Service", width="medium"),
                                               "keywords": st.column_config.TextColumn("Keywords", width="large")})
        if is_admin and st.button("Save catalog", type="primary"):
            new = [{"name": r["name"], "keywords": [k.strip().lower() for k in str(r["keywords"]).split(",") if k.strip()]}
                   for r in edited.to_dict("records") if r.get("name")]
            if act(services.set_catalog, db, user, new, success="Catalog saved."):
                st.rerun()

    with rules_t:
        grid = st.columns(2, gap="medium")
        for i, key in enumerate(DEFAULT_RULES):
            with grid[i % 2], st.container(key=f"card-rule-{key}"):
                val = st.number_input(key.replace("_", " ").capitalize(), value=db.rule(key), min_value=0, step=1,
                                      disabled=not is_admin, key=f"rule-{key}")
                st.caption(RULE_HELP.get(key, ""))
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
            total = sum(r["cost_usd"] or 0 for r in runs)
            html_block('<div class="lx-kpis">'
                       f'<div class="lx-kpi"><div class="k">Runs</div><div class="v">{len(runs)}</div></div>'
                       f'<div class="lx-kpi"><div class="k">Estimated spend</div><div class="v">${total:.4f}</div></div>'
                       f'<div class="lx-kpi"><div class="k">Failed</div><div class="v">'
                       f'{sum(r["status"] == "failed" for r in runs)}</div></div></div>')
            st.dataframe(runs, hide_index=True, width="stretch",
                         column_config={"cost_usd": st.column_config.NumberColumn("Cost (USD)", format="$%.4f"),
                                        "provider_mode": "Providers", "failed_step": "Failed at",
                                        "tokens_in": "Tokens in", "tokens_out": "Tokens out",
                                        "started_at": "Started", "finished_at": "Finished"})
            st.caption("Mock runs show estimated cost from token counts. Live runs will record real usage.")
