"""Screen 5: Draft review. The email on the left, its evidence and checklist on the right.

Buttons are greyed out with a reason when the viewer's role or the draft's state doesn't allow them.
The backend functions refuse the same actions, so the UI is not the only guard.
"""

from __future__ import annotations

import difflib

import streamlit as st

from outreach import permissions, services
from outreach.gate import can_send
from outreach.models import ActionError, Role

from .common import act, can_see_email, current_user, flash, get_db, go, providers, run_async, state_label
from .theme import (avatar, callout, check_item, chip, empty, esc, fmt_time, html_block, page_header, pill,
                    project_block, section, status_pill)

CLAIM_STYLE = {  # status -> (label, tone, border colour)
    "verified": ("Verified", "green", "#2F9E66"),
    "needs_verification": ("Needs verification", "amber", "#E08A00"),
    "removed": ("Removed", "gray", "#B8C0D0"),
    "private_conversation": ("From a conversation (logged)", "violet", "#7A4CE0"),
}
SENIORITY = ["", "ic", "manager", "director", "vp", "c_level", "founder"]


def _pick_draft(db) -> int | None:
    drafts = db.all("SELECT d.id, CASE WHEN d.state = 'draft' AND d.author_id IS NULL THEN 'ready' ELSE d.state "
                    "END AS state, c.name AS company, t.name AS team FROM drafts d JOIN teams t ON "
                    "t.id = d.team_id JOIN companies c ON c.id = t.company_id ORDER BY c.name, t.score DESC, d.id")
    if not drafts:
        empty("No drafts yet", "Add a company and run research.")
        return None
    ids = [d["id"] for d in drafts]
    cur = st.session_state.get("draft_id")
    idx = ids.index(cur) if cur in ids else 0
    did = st.selectbox("Switch draft", ids, index=idx, format_func=lambda i: next(
        f"{d['company']} · {d['team']} · {state_label(d['state'])}" for d in drafts if d["id"] == i))
    st.session_state["draft_id"] = did
    return did


def render() -> None:
    user = current_user()
    db = get_db()
    head, side = st.columns([3, 1.3], vertical_alignment="bottom")
    with side:
        did = _pick_draft(db)
    if did is None:
        return
    services.expire_stale_approvals(db)
    d = db.one("SELECT d.*, t.name AS team, t.company_id, c.name AS company, p.name AS author FROM drafts d JOIN "
               "teams t ON t.id = d.team_id JOIN companies c ON c.id = t.company_id LEFT JOIN profiles p ON "
               "p.id = d.author_id WHERE d.id = ?", (did,))
    contact = db.one("SELECT c.*, p.name AS warm_owner FROM contacts c LEFT JOIN profiles p ON "
                     "p.id = c.warm_owner_id WHERE c.id = ?", (d["contact_id"],)) if d["contact_id"] else None
    gate = can_send(db, did)
    n_approved = db.scalar("SELECT COUNT(*) FROM approvals WHERE draft_id = ? AND draft_version = ? AND "
                           "decision = 'approve'", (did, d["version"]))
    is_author = d["author_id"] == user.id
    can_edit = permissions.can(user, "edit_draft") and (is_author or user.role == Role.APPROVER) and \
        d["state"] in ("draft", "changes_requested", "awaiting_approval", "approved", "gmail_draft")
    problems = services.approval_checks(db, did)

    needed = max(d["approvals_needed"], gate.approvals_needed)
    label = "Ready" if d["state"] == "draft" and not d["author_id"] else state_label(d["state"])
    meta = [status_pill(label), chip("Owner", d["author"] or "unclaimed"), chip("Version", d["version"])]
    if d["state"] == "awaiting_approval":
        meta.append(chip("Approvals", f"{n_approved} of {needed}"))
    elif needed > 1:
        meta.append(pill(f"Needs {needed} approvals", "violet"))
    with head:
        page_header(d["team"], eyebrow=f"{d['company']} · Draft review", icon_name=d["company"], meta=meta)
    flash()

    html_block(project_block(d["project_title"], d["project_summary"]))
    if not d["author_id"]:
        st.space("small")
        callout("Nobody owns this team yet. Claim it from the company page to edit and submit.", tone="blue")
    st.space("small")

    left, right = st.columns([1.6, 1], gap="large")
    with left:
        with st.container(key="card-email"):
            section("Email", "Editing an approved draft sends it back for approval."
                    if d["state"] in ("approved", "gmail_draft") and can_edit else None)
            key = f"{did}-{d['version']}-{d['updated_at']}"
            subject = st.text_input("Subject", d["subject"], key=f"subj-{key}", disabled=not can_edit)
            body = st.text_area("Body", d["body"], height=400, key=f"body-{key}", disabled=not can_edit)
            with st.container(horizontal=True, vertical_alignment="center"):
                if can_edit and st.button("Save edits", icon=":material/save:"):
                    if act(services.edit_draft, db, user, did, subject, body, success="Saved."):
                        st.rerun()
                show_diff = st.toggle("Compare with AI original")
            if show_diff:
                diff = difflib.unified_diff((d["ai_body"] or "").splitlines(), d["body"].splitlines(),
                                            "AI original", "current", lineterm="")
                st.code("\n".join(diff) or "No changes from the AI original.", language="diff")

        with st.container(key="card-actions"):
            _actions(db, user, d, problems, is_author)

    with right:
        with st.container(key="card-checklist"):
            ok = not problems and not gate.blocks
            section("Ready to send?", "All clear" if ok else f"{len(problems) + len(gate.blocks)} to fix")
            items = [check_item(p, "amber") for p in problems]
            items += [check_item(f"Needs a 2nd approval: {e}", "violet") for e in gate.escalations]
            items += [check_item(b + (" (overridden)" if gate.overridden else ""), "red") for b in gate.blocks]
            if not problems:
                items.insert(0, check_item("All checks pass.", "green"))
            html_block("".join(items))
            if gate.blocks and not gate.overridden:
                why = permissions.explain("override") if not permissions.can(user, "override") else None
                reason = st.text_input("Override reason", key=f"ovr-{did}", disabled=bool(why))
                if st.button("Override block", disabled=bool(why) or not reason, help=why):
                    if act(services.override_block, db, user, did, reason, success="Override logged."):
                        st.rerun()

        _claims(db, user, d, can_edit)
        _contact(db, user, d, contact, is_author)

    with st.expander("History"):
        rows = []
        for a in db.all("SELECT a.*, p.name FROM approvals a JOIN profiles p ON p.id = a.approver_id WHERE "
                        "a.draft_id = ? ORDER BY a.created_at", (did,)):
            rows.append(f'<div class="lx-tl"><div class="e">{esc(a["decision"].replace("_", " "))} '
                        f'<span class="lx-faint">v{esc(a["draft_version"])}</span></div><div class="w">{esc(a["name"])} · '
                        f'{esc(fmt_time(a["created_at"]))}' + (f' · <i>{esc(a["note"])}</i>' if a["note"] else "")
                        + "</div></div>")
        for e in db.all("SELECT l.*, p.name FROM outreach_log l LEFT JOIN profiles p ON p.id = l.by_user WHERE "
                        "l.draft_id = ? ORDER BY l.at", (did,)):
            rows.append(f'<div class="lx-tl"><div class="e">{esc(e["event"].replace("_", " "))}</div>'
                        f'<div class="w">{esc(e["name"] or "system")} · {esc(fmt_time(e["at"]))}'
                        + (f' · {esc(e["reason"])}' if e["reason"] else "") + "</div></div>")
        if rows:
            html_block(f'<div class="lx-timeline">{"".join(rows)}</div>')
        else:
            st.caption("No history yet.")


def _claims(db, user, d, can_edit) -> None:
    did = d["id"]
    claims = db.all("SELECT dc.*, s.url, s.title, s.published_at FROM draft_claims dc LEFT JOIN signals s ON "
                    "s.id = dc.signal_id WHERE dc.draft_id = ? ORDER BY dc.marker", (did,))
    signals = db.all("SELECT id, title, url FROM signals WHERE company_id = ?", (d["company_id"],))
    with st.container(key="card-claims"):
        open_n = sum(c["status"] == "needs_verification" for c in claims)
        section("Claims in this email", f"{open_n} need a source" if open_n else f"{len(claims)} checked")
        for i, c in enumerate(claims):
            text, tone, border = CLAIM_STYLE.get(c["status"], (c["status"], "gray", "#B8C0D0"))
            src = ""
            if c["url"]:
                src = (f'<div class="src"><a href="{esc(c["url"])}" target="_blank">{esc(c["title"])}</a>'
                       f' · {esc(c["published_at"] or "")}</div>')
            note = f'<div class="src">{esc(c["note"])}</div>' if c["note"] else ""
            html_block(f'<div class="lx-claim" style="border-color:{border};margin-top:{"0" if i == 0 else "0.9rem"}">'
                       f'<div style="display:flex;gap:0.4rem;align-items:center;margin-bottom:0.25rem">'
                       f'<span class="lx-chip"><b>[{esc(c["marker"])}]</b></span>{pill(text, tone)}</div>'
                       f'<q>{esc(c["claim_text"])}</q>{src}{note}</div>')
            if c["status"] == "needs_verification" and can_edit:
                with st.container(key=f"cardflat-claimfix-{c['id']}"):
                    sig = st.selectbox("Cite a source", [s["id"] for s in signals], index=None, key=f"sig-{c['id']}",
                                       placeholder="Pick the evidence that backs this up",
                                       format_func=lambda i: next(s["title"] for s in signals if s["id"] == i))
                    with st.container(horizontal=True):
                        if st.button("Keep and cite", key=f"cite-{c['id']}", disabled=sig is None, type="primary"):
                            if act(services.resolve_claim, db, user, c["id"], "cite", signal_id=sig):
                                st.rerun()
                        if st.button("Remove sentence", key=f"rm-{c['id']}"):
                            if act(services.resolve_claim, db, user, c["id"], "remove"):
                                st.rerun()
                    with st.expander("Heard it in a conversation instead?"):
                        note = st.text_input("Who told you, and when", key=f"pc-{c['id']}")
                        if st.button("Mark as from a conversation", key=f"pcb-{c['id']}", disabled=not note):
                            if act(services.resolve_claim, db, user, c["id"], "private", note=note):
                                st.rerun()
        if not claims:
            st.caption("This email makes no factual claims.")


def _contact(db, user, d, contact, is_author) -> None:
    did = d["id"]
    with st.container(key="card-contact"):
        section("Recipient")
        if contact:
            show = can_see_email(user, d)
            email = contact["email"] if show else ("hidden (owner and Approvers only)" if contact["email"] else "none")
            badges = [pill("Verified" if contact["verified_at"] else "Not verified",
                           "green" if contact["verified_at"] else "amber"),
                      chip("Source", contact["source"]), chip("Region", contact["region"] or "?")]
            html_block(f'<div class="lx-row" style="align-items:flex-start">{avatar(contact["name"], 40, round_=True)}'
                       f'<div class="grow"><div class="t">{esc(contact["name"])}</div>'
                       f'<div class="s">{esc(contact["title"] or "")}</div><div class="s">{esc(email)}</div>'
                       f'<div class="lx-meta" style="margin-top:0.45rem">{"".join(badges)}</div></div></div>')
            if contact["source"] == "warm":
                ok = st.checkbox(f"OK to mention {contact['warm_owner']}", value=bool(d["warm_ok_to_mention"]),
                                 disabled=contact["warm_owner_id"] != user.id,
                                 help="Only the member who knows this person can tick this.")
                if ok != bool(d["warm_ok_to_mention"]):
                    act(services.set_warm_ok, db, user, did, ok)
                    st.rerun()
        else:
            html_block(f'<div class="lx-muted">No verified contact yet. Suggested role: '
                       f'<b style="color:#1B2337">{esc(d["suggested_role"])}</b>.</div>'
                       f'<div class="lx-faint" style="margin-top:0.3rem">You can also find the person on LinkedIn by '
                       f'hand. We never automate LinkedIn.</div>')
        if is_author and d["state"] in ("draft", "changes_requested", "awaiting_approval", "approved"):
            st.space("small")
            with st.container(horizontal=True):
                if st.button("Find contact", icon=":material/person_search:",
                             help="Uses 1 contact-finder credit."):
                    try:
                        found = run_async(services.find_contact(db, providers(), user, did))
                    except ActionError as exc:
                        st.error(str(exc))
                    else:
                        st.session_state["_flash"] = ("Contact found." if found else
                                                      "No contact found. Use the suggested role or add one by hand.")
                        st.rerun()
            with st.expander("Add a contact by hand"):
                c1, c2 = st.columns(2)
                n = c1.text_input("Name", key=f"cn-{did}")
                t = c2.text_input("Title", key=f"ct-{did}")
                e = st.text_input("Email", key=f"ce-{did}")
                c3, c4 = st.columns(2)
                r = c3.text_input("Country code", key=f"cr-{did}", max_chars=2)
                s = c4.selectbox("Seniority", SENIORITY, key=f"cs-{did}")
                v = st.checkbox("I verified this email", key=f"cv-{did}")
                if st.button("Save contact", disabled=not n.strip()):
                    if act(services.set_contact, db, user, did, name=n, title=t, email=e, verified=v,
                           region=r or None, seniority=s or None):
                        st.rerun()


NEXT_STEP = {
    "draft": "Fix anything on the checklist, then submit it for approval.",
    "changes_requested": "The approver asked for changes. Edit the email, then submit again.",
    "awaiting_approval": "Someone other than the author reviews and approves it.",
    "approved": "Approved. The author creates a Gmail draft; nothing is sent automatically.",
    "gmail_draft": "Open Gmail, review, and press Send yourself. Then confirm here.",
    "sent": "Log what happened, or write a follow-up.",
}


def _actions(db, user, d, problems, is_author) -> None:
    did, state = d["id"], d["state"]
    section("Next step")
    if state in NEXT_STEP:
        st.caption(NEXT_STEP[state])
    note = ""
    if state in ("awaiting_approval", "sent"):
        note = st.text_input("Note for the author (needed to request changes or reject)" if state == "awaiting_approval"
                             else "Note (optional)", key=f"note-{did}")
    bar = st.container(horizontal=True)

    if state in ("draft", "changes_requested"):
        why = None if is_author else "Only the draft's author can submit it."
        if bar.button("Submit for approval", type="primary", disabled=bool(why), help=why, icon=":material/send:"):
            if act(services.submit_for_approval, db, user, did, success="Submitted for approval."):
                st.rerun()

    if state == "awaiting_approval":
        if not permissions.can(user, "approve") or is_author:
            why = "Only an approver who didn't write this can approve."
        elif problems:
            why = "Resolve the checklist first."
        else:
            why = None
        rev_why = None if (permissions.can(user, "approve") and not is_author) else why
        if bar.button("Approve", type="primary", disabled=bool(why), help=why, icon=":material/check:"):
            state_after = act(services.approve, db, user, did, note or None)
            if state_after:
                st.session_state["_flash"] = ("Approved. The author can now create the Gmail draft."
                                              if state_after == "approved" else "Approval recorded; one more needed.")
                st.rerun()
        if bar.button("Request changes", disabled=bool(rev_why) or not note, help=rev_why):
            if act(services.request_changes, db, user, did, note, success="Sent back to the author."):
                st.rerun()
        if bar.button("Reject team", disabled=bool(rev_why) or not note, help=rev_why):
            if act(services.reject_team, db, user, did, note, success="Team rejected."):
                st.rerun()

    if state == "approved":
        why = None if is_author else "Only the author creates the Gmail draft."
        if bar.button("Create Gmail draft", type="primary", disabled=bool(why), help=why, icon=":material/mail:"):
            gid = act(lambda: run_async(services.create_gmail_draft(db, providers(), user, did)))
            if gid:
                st.session_state["_flash"] = (f"Gmail draft created ({gid}). Open Gmail and press Send yourself, "
                                              "then mark it sent here.")
                st.rerun()

    if state == "gmail_draft":
        why = None if is_author else "Only the author marks it sent."
        if bar.button("I pressed Send in Gmail", type="primary", disabled=bool(why), help=why,
                      icon=":material/mark_email_read:"):
            if act(services.mark_sent, db, user, did, success="Marked sent. 90-day team cooldown started."):
                st.rerun()

    if state == "sent":
        for outcome, label in [("replied", "Log reply"), ("no_reply", "No reply"), ("opted_out", "Opted out"),
                               ("bounced", "Bounced")]:
            if bar.button(label, key=f"out-{outcome}"):
                if act(services.log_outcome, db, user, did, outcome, note or None, success=f"Logged: {label}."):
                    st.rerun()
        if is_author and bar.button("Write follow-up", type="primary"):
            new_id = act(services.create_follow_up, db, user, did)
            if new_id:
                go("draft", draft_id=new_id)

    if state not in NEXT_STEP and state != "draft":
        st.caption(f"This draft is {state_label(state).lower()}. No actions left.")
