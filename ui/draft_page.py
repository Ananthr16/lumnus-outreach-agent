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

from .common import act, badge, can_see_email, current_user, flash, get_db, go, providers, run_async, state_label

CLAIM_ICON = {"verified": "OK", "needs_verification": "!! NEEDS VERIFICATION", "removed": "removed",
              "private_conversation": "from a conversation (logged)"}


def _pick_draft(db) -> int | None:
    drafts = db.all("SELECT d.id, CASE WHEN d.state = 'draft' AND d.author_id IS NULL THEN 'ready' ELSE d.state "
                    "END AS state, c.name AS company, t.name AS team FROM drafts d JOIN teams t ON "
                    "t.id = d.team_id JOIN companies c ON c.id = t.company_id ORDER BY c.name, t.score DESC, d.id")
    if not drafts:
        st.info("No drafts yet. Add a company and run research.")
        return None
    ids = [d["id"] for d in drafts]
    cur = st.session_state.get("draft_id")
    idx = ids.index(cur) if cur in ids else 0
    did = st.selectbox("Draft", ids, index=idx, format_func=lambda i: next(
        f"{d['company']} · {d['team']} · {state_label(d['state'])} (#{d['id']})" for d in drafts if d["id"] == i))
    st.session_state["draft_id"] = did
    return did


def render() -> None:
    user = current_user()
    db = get_db()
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

    st.title(f"{d['company']} · {d['team']}")
    flash()
    needed = max(d["approvals_needed"], gate.approvals_needed)
    label = "Ready" if d["state"] == "draft" and not d["author_id"] else state_label(d["state"])
    st.markdown(f"Owner: **{d['author'] or 'unclaimed'}** · State: {badge(label)}"
                + (f" ({n_approved} of {needed} approvals)" if d["state"] == "awaiting_approval" else "")
                + f" · version {d['version']}")
    st.markdown(f"**Proposed project:** {d['project_title']}. {d['project_summary']}")
    if not d["author_id"]:
        st.info("Nobody owns this team yet. Claim it from the company page to edit and submit.")

    left, right = st.columns([3, 2])
    with left:
        key = f"{did}-{d['version']}-{d['updated_at']}"
        subject = st.text_input("Subject", d["subject"], key=f"subj-{key}", disabled=not can_edit)
        body = st.text_area("Body", d["body"], height=420, key=f"body-{key}", disabled=not can_edit)
        if can_edit and st.button("Save edits"):
            if act(services.edit_draft, db, user, did, subject, body, success="Saved."):
                st.rerun()
        if d["state"] in ("approved", "gmail_draft") and can_edit:
            st.caption("Editing an approved draft sends it back for approval.")
        if st.toggle("Show AI original / diff"):
            diff = difflib.unified_diff((d["ai_body"] or "").splitlines(), d["body"].splitlines(),
                                        "AI original", "current", lineterm="")
            st.code("\n".join(diff) or "No changes from the AI original.", language="diff")

    with right:
        st.subheader("Claims")
        signals = db.all("SELECT id, title, url FROM signals WHERE company_id = ?", (d["company_id"],))
        for c in db.all("SELECT dc.*, s.url, s.title, s.published_at FROM draft_claims dc LEFT JOIN signals s ON "
                        "s.id = dc.signal_id WHERE dc.draft_id = ? ORDER BY dc.marker", (did,)):
            with st.container(border=True):
                color = {"needs_verification": "orange", "removed": "gray"}.get(c["status"], "green")
                st.markdown(f"[{c['marker']}] :{color}[{CLAIM_ICON[c['status']]}] \"{c['claim_text']}\"")
                if c["url"]:
                    st.caption(f"[{c['title']}]({c['url']}) · {c['published_at'] or ''}")
                if c["note"]:
                    st.caption(c["note"])
                if c["status"] == "needs_verification" and can_edit:
                    sig = st.selectbox("Source", [s["id"] for s in signals], index=None, key=f"sig-{c['id']}",
                                       format_func=lambda i: next(s["title"] for s in signals if s["id"] == i))
                    a, b = st.columns(2)
                    if a.button("Keep + cite", key=f"cite-{c['id']}", disabled=sig is None):
                        if act(services.resolve_claim, db, user, c["id"], "cite", signal_id=sig):
                            st.rerun()
                    if b.button("Remove sentence", key=f"rm-{c['id']}"):
                        if act(services.resolve_claim, db, user, c["id"], "remove"):
                            st.rerun()
                    note = st.text_input("Or: from a conversation, not public (who, when)", key=f"pc-{c['id']}")
                    if note and st.button("Mark as from a conversation", key=f"pcb-{c['id']}"):
                        if act(services.resolve_claim, db, user, c["id"], "private", note=note):
                            st.rerun()

        st.subheader("Contact")
        if contact:
            show = can_see_email(user, d)
            email = contact["email"] if show else ("hidden (owner and Approvers only)" if contact["email"] else "none")
            verified = "verified" if contact["verified_at"] else "NOT verified"
            st.markdown(f"**{contact['name']}**, {contact['title'] or ''}  \n{email} · {verified} · "
                        f"source: {contact['source']} · region: {contact['region'] or '?'}")
            if contact["source"] == "warm":
                ok = st.checkbox(f"OK to mention {contact['warm_owner']}", value=bool(d["warm_ok_to_mention"]),
                                 disabled=contact["warm_owner_id"] != user.id,
                                 help="Only the member who knows this person can tick this.")
                if ok != bool(d["warm_ok_to_mention"]):
                    act(services.set_warm_ok, db, user, did, ok)
                    st.rerun()
        else:
            st.markdown(f"No verified contact. Suggested role: **{d['suggested_role']}**. "
                        "Find the person on LinkedIn by hand (we never automate LinkedIn).")
        if is_author and d["state"] in ("draft", "changes_requested", "awaiting_approval", "approved"):
            if st.button("Find contact (uses 1 contact-finder credit)"):
                try:
                    found = run_async(services.find_contact(db, providers(), user, did))
                except ActionError as exc:
                    st.error(str(exc))
                else:
                    st.session_state["_flash"] = ("Contact found." if found else
                                                  "No contact found. Use the suggested role or add one by hand.")
                    st.rerun()
            with st.expander("Add a contact by hand"):
                n = st.text_input("Name", key=f"cn-{did}")
                t = st.text_input("Title", key=f"ct-{did}")
                e = st.text_input("Email", key=f"ce-{did}")
                v = st.checkbox("I verified this email", key=f"cv-{did}")
                r = st.text_input("Country code", key=f"cr-{did}", max_chars=2)
                s = st.selectbox("Seniority", ["", "ic", "manager", "director", "vp", "c_level", "founder"],
                                 key=f"cs-{did}")
                if st.button("Save contact", disabled=not n.strip()):
                    if act(services.set_contact, db, user, did, name=n, title=t, email=e, verified=v,
                           region=r or None, seniority=s or None):
                        st.rerun()

        st.subheader("Checklist")
        problems = services.approval_checks(db, did)
        if not problems:
            st.markdown(":green[All checks pass.]")
        for p in problems:
            st.markdown(f":orange[- {p}]")
        for e in gate.escalations:
            st.markdown(f":violet[Needs a 2nd approval: {e}]")
        if gate.blocks:
            st.markdown(":red[**Blocked**]" + (" (overridden)" if gate.overridden else ""))
            for b in gate.blocks:
                st.markdown(f":red[- {b}]")
            if not gate.overridden:
                why = permissions.explain("override") if not permissions.can(user, "override") else None
                reason = st.text_input("Override reason", key=f"ovr-{did}", disabled=bool(why))
                if st.button("Override block", disabled=bool(why) or not reason, help=why):
                    if act(services.override_block, db, user, did, reason, success="Override logged."):
                        st.rerun()

    st.divider()
    _actions(db, user, d, problems, is_author)

    with st.expander("History"):
        for a in db.all("SELECT a.*, p.name FROM approvals a JOIN profiles p ON p.id = a.approver_id WHERE "
                        "a.draft_id = ? ORDER BY a.created_at", (did,)):
            st.markdown(f"v{a['draft_version']} · **{a['decision'].replace('_', ' ')}** by {a['name']} · "
                        f"{a['created_at'][:16]}" + (f" · _{a['note']}_" if a["note"] else ""))
        for e in db.all("SELECT l.*, p.name FROM outreach_log l LEFT JOIN profiles p ON p.id = l.by_user WHERE "
                        "l.draft_id = ? ORDER BY l.at", (did,)):
            st.caption(f"{e['at'][:16]} {e['event']} by {e['name'] or 'system'} {e['reason'] or ''}")


def _actions(db, user, d, problems, is_author) -> None:
    did, state = d["id"], d["state"]
    note = st.text_input("Note for the author (needed to request changes or reject)", key=f"note-{did}")
    cols = st.columns(4)

    if state in ("draft", "changes_requested"):
        why = None if is_author else "Only the draft's author can submit it."
        if cols[0].button("Submit for approval", type="primary", disabled=bool(why), help=why):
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
        if cols[0].button("Request changes", disabled=bool(rev_why) or not note, help=rev_why):
            if act(services.request_changes, db, user, did, note, success="Sent back to the author."):
                st.rerun()
        if cols[1].button("Reject team", disabled=bool(rev_why) or not note, help=rev_why):
            if act(services.reject_team, db, user, did, note, success="Team rejected."):
                st.rerun()
        if cols[3].button("Approve", type="primary", disabled=bool(why), help=why):
            state_after = act(services.approve, db, user, did, note or None)
            if state_after:
                st.session_state["_flash"] = ("Approved. The author can now create the Gmail draft."
                                              if state_after == "approved" else "Approval recorded; one more needed.")
                st.rerun()

    if state == "approved":
        why = None if is_author else "Only the author creates the Gmail draft."
        if cols[0].button("Create Gmail draft", type="primary", disabled=bool(why), help=why):
            gid = act(lambda: run_async(services.create_gmail_draft(db, providers(), user, did)))
            if gid:
                st.session_state["_flash"] = (f"Gmail draft created ({gid}). Open Gmail and press Send yourself, "
                                              "then mark it sent here.")
                st.rerun()

    if state == "gmail_draft":
        st.info("Nothing is sent automatically. Open Gmail, review, and press Send. Then confirm here.")
        why = None if is_author else "Only the author marks it sent."
        if cols[0].button("I pressed Send in Gmail", type="primary", disabled=bool(why), help=why):
            if act(services.mark_sent, db, user, did, success="Marked sent. 90-day team cooldown started."):
                st.rerun()

    if state == "sent":
        for i, (outcome, label) in enumerate([("replied", "Log reply"), ("no_reply", "No reply"),
                                              ("opted_out", "Opted out"), ("bounced", "Bounced")]):
            if cols[i].button(label, key=f"out-{outcome}"):
                if act(services.log_outcome, db, user, did, outcome, note or None, success=f"Logged: {label}."):
                    st.rerun()
        if is_author and st.button("Write follow-up"):
            new_id = act(services.create_follow_up, db, user, did)
            if new_id:
                go("draft", draft_id=new_id)
