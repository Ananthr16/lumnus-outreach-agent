"""Backend actions. Every write the UI makes goes through one of these functions.

Each action checks the user's role and the record's state before it writes, and logs to
outreach_log. The Streamlit pages never write to tables directly, so the rules hold even if
the UI is replaced. Nothing here sends email: the furthest an action goes is creating a
Gmail *draft*, and a person presses Send in Gmail.
"""

from __future__ import annotations

import hashlib
import json
import re
import sqlite3
from datetime import timedelta

from . import permissions
from .config import get_config
from .db import Database, days_ago, iso, now, parse_ts
from .gate import can_send
from .keys import name_key, normalize_domain, similarity, team_key
from .models import CLOSED_STATES, ActionError, DraftState, DuplicateCompany, Role, User
from .pipeline import run_company
from .providers.base import CompanyCandidate, Providers

_CLOSED_SQL = ",".join(f"'{s.value}'" for s in CLOSED_STATES)
_MARKER = re.compile(r"\[(\d+)\]")


# ---------------------------------------------------------------- helpers
def get_user(db: Database, user_id: str) -> User:
    row = db.one("SELECT * FROM profiles WHERE id = ?", (user_id,))
    if not row:
        raise ActionError("Unknown user.")
    return User(row["id"], row["name"], row["email"], Role(row["role"]))


def list_users(db: Database) -> list[User]:
    return [User(r["id"], r["name"], r["email"], Role(r["role"]))
            for r in db.all("SELECT * FROM profiles WHERE active = 1 ORDER BY name")]


def _log(db: Database, event: str, *, company_id: int, by: str | None, team_id: int | None = None,
         contact_id: int | None = None, draft_id: int | None = None, reason: str | None = None,
         gmail_message_id: str | None = None) -> None:
    db.execute(
        "INSERT INTO outreach_log (company_id, team_id, contact_id, draft_id, event, by_user, reason, gmail_message_id)"
        " VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        (company_id, team_id, contact_id, draft_id, event, by, reason, gmail_message_id))


def _draft(db: Database, draft_id: int) -> dict:
    d = db.one("SELECT d.*, t.company_id, t.name AS team_name, t.claimed_by FROM drafts d "
               "JOIN teams t ON t.id = d.team_id WHERE d.id = ?", (draft_id,))
    if not d:
        raise ActionError("Draft not found.")
    return d


def _touch(db: Database, draft_id: int, **fields) -> None:
    fields["updated_at"] = iso(now())
    cols = ", ".join(f"{k} = ?" for k in fields)
    db.execute(f"UPDATE drafts SET {cols} WHERE id = ?", (*fields.values(), draft_id))


def text_hash(subject: str, body: str) -> str:
    return hashlib.sha256(f"{subject}\n\n{body}".encode()).hexdigest()


def _require_author(user: User, d: dict, what: str) -> None:
    if d["author_id"] != user.id:
        raise ActionError(f"Only the draft's author can {what}.")


# ---------------------------------------------------------------- companies
def find_company_matches(db: Database, name: str, domain: str | None = None) -> list[dict]:
    """Dedupe check as you type: exact key, domain, alias, then fuzzy name."""
    if not name.strip() and not domain:
        return []
    key = name_key(name) if name.strip() else None
    dom = normalize_domain(domain) if domain else None
    out: list[dict] = []
    for c in db.all("SELECT id, name, domain, aliases, created_at FROM companies"):
        aliases = [name_key(a) for a in json.loads(c["aliases"] or "[]")]
        why = None
        if dom and c["domain"].lower() == dom:
            why = "same domain"
        elif key and name_key(c["name"]) == key:
            why = "same name"
        elif key and key in aliases:
            why = "known alias"
        elif key and len(key) >= 3 and similarity(key, name_key(c["name"])) >= 0.8:
            why = "similar name"
        if why:
            out.append({**c, "why": why})
    return out


async def resolve_company(providers: Providers, name: str) -> list[CompanyCandidate]:
    return await providers.search.resolve_company(name)


def add_company(db: Database, user: User, name: str, domain: str, *, aliases: list[str] | None = None,
                warm: dict | None = None) -> int:
    """Create a company (and optional warm contact). Raises DuplicateCompany if it exists already."""
    permissions.require(user, "add_company")
    name, dom = name.strip(), normalize_domain(domain)
    if not name or not dom:
        raise ActionError("A company needs a name and a web domain.")
    matches = [m for m in find_company_matches(db, name, dom) if m["why"] != "similar name"]
    if matches:
        m = matches[0]
        raise DuplicateCompany(m["id"], f"This looks like {m['name']} ({m['domain']}), already added "
                                        f"{m['created_at'][:10]}. Open it?")
    warm_note = None
    if warm and warm.get("name"):
        warm_note = f"{warm['name']} ({warm.get('title') or 'title unknown'}), known by {user.name}"
    with db.tx():
        company_id = db.execute(
            "INSERT INTO companies (name, domain, name_key, aliases, warm_contact_note, created_by) "
            "VALUES (?, ?, ?, ?, ?, ?)", (name, dom, name_key(name), json.dumps(aliases or []), warm_note, user.id))
        if warm and warm.get("name"):
            try:
                db.execute(
                    "INSERT INTO contacts (company_id, name, title, email, source, verified_at, region, seniority, "
                    "warm_owner_id, warm_how_known) VALUES (?, ?, ?, ?, 'warm', ?, ?, ?, ?, ?)",
                    (company_id, warm["name"], warm.get("title"), (warm.get("email") or None),
                     iso(now()) if warm.get("email") else None, warm.get("region"), warm.get("seniority"),
                     user.id, warm.get("how_known")))
            except sqlite3.IntegrityError as exc:
                raise ActionError(f"{warm.get('email')} is already a contact in the tracker.") from exc
    return company_id


def queue_research(db: Database, user: User, company_id: int) -> int:
    has_run = db.scalar("SELECT 1 FROM runs WHERE company_id = ?", (company_id,))
    permissions.require(user, "rerun_research" if has_run else "add_company")
    try:
        return db.execute("INSERT INTO jobs (company_id, requested_by) VALUES (?, ?)", (company_id, user.id))
    except sqlite3.IntegrityError as exc:
        raise ActionError("Research is already queued or running for this company.") from exc


async def process_job(db: Database, providers: Providers, job_id: int, progress=None) -> int:
    """Work one queued job. In the prototype the page calls this right after queueing it."""
    job = db.one("SELECT * FROM jobs WHERE id = ?", (job_id,))
    if not job or job["status"] != "queued":
        raise ActionError("Job is not queued.")
    db.execute("UPDATE jobs SET status = 'running', attempts = attempts + 1, started_at = ? WHERE id = ?",
               (iso(now()), job_id))
    try:
        run_id = await run_company(db, providers, job["company_id"], job["requested_by"], progress)
    except Exception as exc:
        db.execute("UPDATE jobs SET status = 'failed', error = ?, finished_at = ? WHERE id = ?",
                   (str(exc), iso(now()), job_id))
        raise
    db.execute("UPDATE jobs SET status = 'done', finished_at = ? WHERE id = ?", (iso(now()), job_id))
    return run_id


def similar_teams(db: Database, team_id: int, threshold: float = 0.6) -> list[dict]:
    """Near-duplicate team names in the same company (pg_trgm similar_teams() in Postgres)."""
    t = db.one("SELECT company_id, team_key FROM teams WHERE id = ?", (team_id,))
    if not t:
        return []
    rows = db.all("SELECT id, name, team_key FROM teams WHERE company_id = ? AND id <> ?", (t["company_id"], team_id))
    return [r for r in rows if similarity(r["team_key"], t["team_key"]) > threshold]


def log_outside_contact(db: Database, user: User, team_id: int, note: str) -> None:
    permissions.require(user, "add_company")
    t = db.one("SELECT company_id FROM teams WHERE id = ?", (team_id,))
    if not note.strip():
        raise ActionError("Say who was contacted and how.")
    _log(db, "outside_contact", company_id=t["company_id"], team_id=team_id, by=user.id, reason=note)


# ---------------------------------------------------------------- claiming
def claim_team(db: Database, user: User, team_id: int) -> int:
    permissions.require(user, "claim_team")
    t = db.one("SELECT t.*, p.name AS claimer FROM teams t LEFT JOIN profiles p ON p.id = t.claimed_by "
               "WHERE t.id = ?", (team_id,))
    if not t:
        raise ActionError("Team not found.")
    expires = parse_ts(t["claim_expires_at"])
    if t["claimed_by"] and t["claimed_by"] != user.id and expires and expires > now():
        raise ActionError(f"Claimed by {t['claimer']}. You can comment, or ask an Approver to reassign it.")
    d = db.one(f"SELECT * FROM drafts WHERE team_id = ? AND state NOT IN ({_CLOSED_SQL})", (team_id,))
    if not d:
        raise ActionError("This team has no draft yet (weak idea or already closed). Re-run research first.")
    with db.tx():
        db.execute("UPDATE teams SET claimed_by = ?, claim_expires_at = ? WHERE id = ?",
                   (user.id, iso(now() + timedelta(days=db.rule("claim_expiry_days"))), team_id))
        body = d["body"].replace("{sender_name}", user.name)
        # A claim hands authorship to the claimer. Approvals already given stay tied to the old author's version.
        _touch(db, d["id"], author_id=user.id, body=body)
        _log(db, "claimed", company_id=t["company_id"], team_id=team_id, draft_id=d["id"], by=user.id)
    return d["id"]


# ---------------------------------------------------------------- editing
def _sync_claims(db: Database, draft_id: int, body: str) -> None:
    """New [n] markers get a 'needs verification' claim; markers removed from the text mark their claim removed."""
    markers = {int(m) for m in _MARKER.findall(body)}
    existing = {r["marker"]: r for r in db.all("SELECT * FROM draft_claims WHERE draft_id = ?", (draft_id,))}
    for m in markers - existing.keys():
        db.execute("INSERT INTO draft_claims (draft_id, marker, claim_text, status) VALUES (?, ?, ?, 'needs_verification')",
                   (draft_id, m, f"Hand-written claim at [{m}]"))
    for m, row in existing.items():
        if m not in markers and row["status"] != "removed":
            db.execute("UPDATE draft_claims SET status = 'removed' WHERE id = ?", (row["id"],))


def _can_edit(user: User, d: dict) -> bool:
    if not permissions.can(user, "edit_draft"):
        return False
    return d["author_id"] == user.id or user.role == Role.APPROVER


def edit_draft(db: Database, user: User, draft_id: int, subject: str, body: str) -> None:
    d = _draft(db, draft_id)
    if not _can_edit(user, d):
        raise ActionError("Only the team's owner (or an Approver, as a reviewer edit) can edit this draft.")
    if d["state"] in {s.value for s in CLOSED_STATES} | {"blocked", "paused"}:
        raise ActionError(f"A {d['state']} draft can't be edited.")
    if subject == d["subject"] and body == d["body"]:
        return
    with db.tx():
        fields: dict = {"subject": subject, "body": body}
        if d["state"] in ("approved", "gmail_draft"):
            fields.update(state=DraftState.AWAITING_APPROVAL.value, version=d["version"] + 1,
                          approved_hash=None, approved_at=None)
            _log(db, "edited_after_approval", company_id=d["company_id"], team_id=d["team_id"], draft_id=draft_id,
                 by=user.id, reason="Edited after approval; needs approval again.")
        elif d["state"] == "awaiting_approval":
            fields["version"] = d["version"] + 1  # approvals on the old text no longer count
        _touch(db, draft_id, **fields)
        _sync_claims(db, draft_id, body)


def resolve_claim(db: Database, user: User, claim_id: int, action: str, *, signal_id: int | None = None,
                  note: str | None = None) -> None:
    """action: 'cite' (link a signal), 'remove' (drop the sentence), 'private' (from a conversation, logged)."""
    c = db.one("SELECT * FROM draft_claims WHERE id = ?", (claim_id,))
    if not c:
        raise ActionError("Claim not found.")
    d = _draft(db, c["draft_id"])
    if not _can_edit(user, d):
        raise ActionError("Only the team's owner or an Approver can resolve claims.")
    with db.tx():
        if action == "cite":
            if not signal_id:
                raise ActionError("Pick a source to cite.")
            db.execute("UPDATE draft_claims SET signal_id = ?, status = 'verified', note = ? WHERE id = ?",
                       (signal_id, note or f"Cited by {user.name}", claim_id))
        elif action == "remove":
            pattern = re.compile(r"[^.!?\n]*\[" + str(c["marker"]) + r"\][^.!?\n]*[.!?]?[ \t]*")
            edit_draft(db, user, d["id"], d["subject"], pattern.sub("", d["body"], count=1))
            db.execute("UPDATE draft_claims SET status = 'removed' WHERE id = ?", (claim_id,))
        elif action == "private":
            if not (note or "").strip():
                raise ActionError("Say who told you and when.")
            # Logged on the claim itself (who/when in the note), not as a dedupe override.
            db.execute("UPDATE draft_claims SET status = 'private_conversation', note = ? WHERE id = ?",
                       (f"{user.name}: {note}", claim_id))
        else:
            raise ActionError(f"Unknown claim action {action!r}.")
        if d["state"] in ("approved", "gmail_draft") and action != "remove":
            _touch(db, d["id"], state="awaiting_approval", version=d["version"] + 1, approved_hash=None,
                   approved_at=None)


# ---------------------------------------------------------------- contacts
def set_contact(db: Database, user: User, draft_id: int, *, name: str, title: str | None, email: str | None,
                verified: bool, region: str | None = None, seniority: str | None = None,
                source: str = "manual") -> int:
    d = _draft(db, draft_id)
    if d["author_id"] != user.id and user.role != Role.APPROVER:
        raise ActionError("Only the team's owner or an Approver can choose the contact.")
    email = (email or "").strip() or None
    with db.tx():
        existing = db.one("SELECT * FROM contacts WHERE lower(email) = lower(?)", (email,)) if email else None
        if existing and existing["company_id"] != d["company_id"]:
            raise ActionError(f"{email} is already a contact for another company.")
        if existing:
            contact_id = existing["id"]
            db.execute("UPDATE contacts SET team_id = COALESCE(team_id, ?) WHERE id = ?", (d["team_id"], contact_id))
        else:
            contact_id = db.execute(
                "INSERT INTO contacts (company_id, team_id, name, title, email, source, verified_at, region, seniority)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (d["company_id"], d["team_id"], name, title, email, source, iso(now()) if verified else None,
                 region, seniority))
        _touch(db, draft_id, contact_id=contact_id)
    return contact_id


async def find_contact(db: Database, providers: Providers, user: User, draft_id: int) -> int | None:
    """Spends one contact-finder credit (Hunter in live mode). Only for a claimed team's draft."""
    permissions.require(user, "find_contact")
    d = _draft(db, draft_id)
    _require_author(user, d, "look up a contact")
    company = db.one("SELECT * FROM companies WHERE id = ?", (d["company_id"],))
    team = db.one("SELECT * FROM teams WHERE id = ?", (d["team_id"],))
    found = await providers.contacts.find_contact(company["domain"], team["name"], team["function"])
    if not found:
        return None
    return set_contact(db, user, draft_id, name=found.name, title=found.title, email=found.email,
                       verified=found.verified, region=found.region, seniority=found.seniority, source="hunter")


def set_warm_ok(db: Database, user: User, draft_id: int, ok: bool) -> None:
    d = _draft(db, draft_id)
    c = db.one("SELECT * FROM contacts WHERE id = ?", (d["contact_id"],)) if d["contact_id"] else None
    if not c or c["source"] != "warm":
        raise ActionError("This draft has no warm connection.")
    if c["warm_owner_id"] != user.id:
        raise ActionError("Only the member who knows this person can OK the mention.")
    _touch(db, draft_id, warm_ok_to_mention=1 if ok else 0)


# ---------------------------------------------------------------- approval
def approval_checks(db: Database, draft_id: int) -> list[str]:
    """Pre-approval gates. Approve stays disabled while this list is non-empty."""
    d = _draft(db, draft_id)
    problems: list[str] = []
    open_claims = db.scalar("SELECT COUNT(*) FROM draft_claims WHERE draft_id = ? AND status = 'needs_verification'",
                            (draft_id,))
    if open_claims:
        problems.append(f"{open_claims} claim{'s' if open_claims > 1 else ''} still need verification.")
    contact = db.one("SELECT * FROM contacts WHERE id = ?", (d["contact_id"],)) if d["contact_id"] else None
    if contact:
        if not contact["email"] or not contact["verified_at"]:
            problems.append("The contact's email is not verified (verify it, or clear the contact to use a role).")
        if contact["source"] == "warm" and contact["warm_owner_id"]:
            owner = db.scalar("SELECT name FROM profiles WHERE id = ?", (contact["warm_owner_id"],))
            if owner and owner in d["body"] and not d["warm_ok_to_mention"]:
                problems.append(f"Waiting for {owner} to OK being mentioned (or remove the mention).")
    elif not d["suggested_role"]:
        problems.append("No contact and no suggested role.")
    if "{sender_name}" in d["body"]:
        problems.append("The sign-off still has the {sender_name} placeholder.")
    if "won't contact you again" not in d["body"] and "opt out" not in d["body"].lower():
        problems.append("The opt-out line is missing from the footer.")
    gate = can_send(db, draft_id)
    problems += gate.hard_blocks
    if gate.blocks and not gate.overridden:
        problems += [f"Blocked: {b}" for b in gate.blocks]
    return problems


def submit_for_approval(db: Database, user: User, draft_id: int) -> None:
    permissions.require(user, "submit_draft")
    d = _draft(db, draft_id)
    _require_author(user, d, "submit it")
    if d["state"] not in ("draft", "changes_requested"):
        raise ActionError(f"A draft in state '{d['state']}' can't be submitted.")
    gate = can_send(db, draft_id)
    if gate.hard_blocks:
        raise ActionError(" ".join(gate.hard_blocks))
    if gate.blocks and not gate.overridden:
        raise ActionError("Blocked: " + " ".join(gate.blocks) + " Ask an Approver for an override.")
    with db.tx():
        _touch(db, draft_id, state="awaiting_approval", approvals_needed=gate.approvals_needed)
        _log(db, "submitted", company_id=d["company_id"], team_id=d["team_id"], draft_id=draft_id, by=user.id,
             contact_id=d["contact_id"])


def approve(db: Database, user: User, draft_id: int, note: str | None = None) -> str:
    """Record one approval. Returns the new state ('awaiting_approval' if a second approval is still needed)."""
    permissions.require(user, "approve")
    expire_stale_approvals(db)
    d = _draft(db, draft_id)
    if d["author_id"] == user.id:
        raise ActionError("Only an approver who didn't write this can approve.")
    if d["state"] != "awaiting_approval":
        raise ActionError(f"Only drafts awaiting approval can be approved (this one is '{d['state']}').")
    problems = approval_checks(db, draft_id)
    if problems:
        raise ActionError("Can't approve yet: " + " ".join(problems))
    gate = can_send(db, draft_id)
    needed = max(d["approvals_needed"], gate.approvals_needed)
    with db.tx():
        try:
            db.execute("INSERT INTO approvals (draft_id, draft_version, approver_id, decision, note) "
                       "VALUES (?, ?, ?, 'approve', ?)", (draft_id, d["version"], user.id, note))
        except sqlite3.IntegrityError as exc:
            raise ActionError("You already approved this version.") from exc
        approvers = db.all("SELECT a.approver_id, p.role FROM approvals a JOIN profiles p ON p.id = a.approver_id "
                           "WHERE a.draft_id = ? AND a.draft_version = ? AND a.decision = 'approve'",
                           (draft_id, d["version"]))
        enough = len(approvers) >= needed and (needed == 1 or any(a["role"] == "approver" for a in approvers))
        if enough:
            _touch(db, draft_id, state="approved", approvals_needed=needed, approved_at=iso(now()),
                   approved_hash=text_hash(d["subject"], d["body"]))
            state = "approved"
        else:
            _touch(db, draft_id, approvals_needed=needed)
            state = "awaiting_approval"
        _log(db, "approved", company_id=d["company_id"], team_id=d["team_id"], draft_id=draft_id, by=user.id,
             reason=f"{len(approvers)} of {needed}" + (f": {note}" if note else ""))
    return state


def request_changes(db: Database, user: User, draft_id: int, note: str) -> None:
    permissions.require(user, "approve")
    d = _draft(db, draft_id)
    if d["author_id"] == user.id:
        raise ActionError("You can't review your own draft.")
    if d["state"] != "awaiting_approval":
        raise ActionError("Only drafts awaiting approval can be sent back.")
    if not note.strip():
        raise ActionError("Say what needs to change.")
    with db.tx():
        db.execute("INSERT OR REPLACE INTO approvals (draft_id, draft_version, approver_id, decision, note) "
                   "VALUES (?, ?, ?, 'request_changes', ?)", (draft_id, d["version"], user.id, note))
        _touch(db, draft_id, state="changes_requested")
        _log(db, "changes_requested", company_id=d["company_id"], team_id=d["team_id"], draft_id=draft_id,
             by=user.id, reason=note)


def reject_team(db: Database, user: User, draft_id: int, note: str) -> None:
    permissions.require(user, "approve")
    d = _draft(db, draft_id)
    if d["author_id"] == user.id:
        raise ActionError("You can't review your own draft.")
    if not note.strip():
        raise ActionError("Say why this team isn't worth pursuing.")
    with db.tx():
        _touch(db, draft_id, state="rejected")
        _log(db, "rejected", company_id=d["company_id"], team_id=d["team_id"], draft_id=draft_id, by=user.id,
             reason=note)


def override_block(db: Database, user: User, draft_id: int, reason: str) -> None:
    """Approver-only. Lets a blocked draft proceed and escalates it to two approvals."""
    permissions.require(user, "override")
    if not reason.strip():
        raise ActionError("An override needs a written reason.")
    d = _draft(db, draft_id)
    gate = can_send(db, draft_id)
    if gate.hard_blocks:
        raise ActionError("Do-not-contact and opt-outs can't be overridden.")
    if not gate.blocks:
        raise ActionError("Nothing to override.")
    with db.tx():
        _log(db, "override", company_id=d["company_id"], team_id=d["team_id"], draft_id=draft_id, by=user.id,
             reason=reason + " | Overrode: " + " ".join(gate.blocks))
        _touch(db, draft_id, approvals_needed=2)


def expire_stale_approvals(db: Database) -> int:
    """Approved but not turned into a Gmail draft within N days -> back to Awaiting approval."""
    days = db.rule("approval_expiry_days")
    stale = db.all("SELECT d.id, d.version, d.team_id, t.company_id FROM drafts d JOIN teams t ON t.id = d.team_id "
                   "WHERE d.state = 'approved' AND d.approved_at < ?", (days_ago(days),))
    with db.tx():
        for s in stale:
            _touch(db, s["id"], state="awaiting_approval", version=s["version"] + 1, approved_hash=None,
                   approved_at=None)
            _log(db, "expired", company_id=s["company_id"], team_id=s["team_id"], draft_id=s["id"], by=None,
                 reason=f"Approved but unsent for {days} days; evidence may be stale.")
    return len(stale)


# ---------------------------------------------------------------- sending (never automatic)
async def create_gmail_draft(db: Database, providers: Providers, user: User, draft_id: int) -> str:
    """Approved text -> a draft in Gmail. Does NOT send. A person opens Gmail and presses Send."""
    permissions.require(user, "create_gmail_draft")
    expire_stale_approvals(db)
    d = _draft(db, draft_id)
    _require_author(user, d, "create the Gmail draft")
    if d["state"] != "approved":
        raise ActionError("Only approved drafts can go to Gmail.")
    if d["approved_hash"] != text_hash(d["subject"], d["body"]):
        raise ActionError("The text changed after approval. It needs approval again.")
    gate = can_send(db, draft_id)
    if not gate.allowed:
        raise ActionError("Send gate: " + " ".join(gate.hard_blocks + gate.blocks))
    contact = db.one("SELECT * FROM contacts WHERE id = ?", (d["contact_id"],)) if d["contact_id"] else None
    if not contact or not contact["email"] or not contact["verified_at"]:
        raise ActionError("Add a verified email for the contact before creating the Gmail draft.")
    gmail_id = await providers.mail.create_draft(contact["email"], d["subject"], d["body"])
    with db.tx():
        _touch(db, draft_id, state="gmail_draft")
        _log(db, "gmail_draft", company_id=d["company_id"], team_id=d["team_id"], contact_id=contact["id"],
             draft_id=draft_id, by=user.id, gmail_message_id=gmail_id)
    return gmail_id


def mark_sent(db: Database, user: User, draft_id: int) -> None:
    """The author confirms they pressed Send in Gmail. Starts the 90-day team cooldown."""
    permissions.require(user, "log_outcome")
    d = _draft(db, draft_id)
    _require_author(user, d, "mark it sent")
    if d["state"] != "gmail_draft":
        raise ActionError("Create the Gmail draft first, then press Send in Gmail.")
    with db.tx():
        _touch(db, draft_id, state="sent")
        db.execute("UPDATE teams SET cooldown_until = ? WHERE id = ?",
                   (iso(now() + timedelta(days=db.rule("team_cooldown_days"))), d["team_id"]))
        _log(db, "sent", company_id=d["company_id"], team_id=d["team_id"], contact_id=d["contact_id"],
             draft_id=draft_id, by=user.id)


def log_outcome(db: Database, user: User, draft_id: int, outcome: str, note: str | None = None) -> None:
    """outcome: replied | no_reply | opted_out | bounced."""
    permissions.require(user, "log_outcome")
    d = _draft(db, draft_id)
    if d["author_id"] != user.id and user.role != Role.APPROVER:
        raise ActionError("Only the team's owner or an Approver can log replies.")
    if d["state"] != "sent":
        raise ActionError("Log an outcome only after the email is sent.")
    if outcome not in ("replied", "no_reply", "opted_out", "bounced"):
        raise ActionError(f"Unknown outcome {outcome!r}.")
    with db.tx():
        if outcome != "bounced":
            _touch(db, draft_id, state=outcome)
        _log(db, outcome, company_id=d["company_id"], team_id=d["team_id"], contact_id=d["contact_id"],
             draft_id=draft_id, by=user.id, reason=note)
        if outcome == "opted_out" and d["contact_id"]:
            email = db.scalar("SELECT email FROM contacts WHERE id = ?", (d["contact_id"],))
            if email:
                db.execute("INSERT INTO do_not_contact (email, reason, added_by) VALUES (?, ?, ?) "
                           "ON CONFLICT DO NOTHING", (email, "Opted out", user.id))
        if outcome == "replied":
            others = db.all(
                f"SELECT d.id, d.team_id FROM drafts d JOIN teams t ON t.id = d.team_id WHERE t.company_id = ? "
                f"AND d.id <> ? AND d.state NOT IN ({_CLOSED_SQL}) AND d.state <> 'paused'",
                (d["company_id"], draft_id))
            for o in others:
                _touch(db, o["id"], state="paused")
                _log(db, "paused", company_id=d["company_id"], team_id=o["team_id"], draft_id=o["id"], by=user.id,
                     reason=f"{d['team_name']} replied; other teams pause until the owner decides.")


def create_follow_up(db: Database, user: User, draft_id: int) -> int:
    d = _draft(db, draft_id)
    _require_author(user, d, "write a follow-up")
    if d["state"] != "sent":
        raise ActionError("Follow-ups are for sent emails with no reply yet.")
    sent_at = db.scalar("SELECT at FROM outreach_log WHERE draft_id = ? AND event = 'sent'", (draft_id,))
    wait = db.rule("follow_up_after_days")
    if parse_ts(sent_at) > now() - timedelta(days=wait):
        raise ActionError(f"Wait {wait} days after sending before following up.")
    depth, cur = 0, d
    while cur and cur["follow_up_of"]:
        depth += 1
        cur = db.one("SELECT * FROM drafts WHERE id = ?", (cur["follow_up_of"],))
    if depth >= db.rule("max_follow_ups"):
        raise ActionError("Already followed up the maximum number of times; mark it No reply.")
    body = (f"Hi,\n\nFollowing up on my note about {d['project_title']}. Happy to share a one-page outline "
            f"if that's easier.\n\nBest,\n{user.name}\nLumnus Consulting\n\n"
            "If you'd rather not hear from us, reply \"no thanks\" and we won't contact you again.")
    with db.tx():
        new_id = db.execute(
            "INSERT INTO drafts (team_id, contact_id, author_id, project_title, project_summary, subject, body, "
            "ai_subject, ai_body, follow_up_of, warm_ok_to_mention) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (d["team_id"], d["contact_id"], user.id, d["project_title"], d["project_summary"], "Re: " + d["subject"],
             body, "Re: " + d["subject"], body, draft_id, d["warm_ok_to_mention"]))
        _touch(db, draft_id, state="superseded")
    return new_id


# ---------------------------------------------------------------- do-not-contact and admin
def add_dnc(db: Database, user: User, *, email: str | None = None, domain: str | None = None, reason: str) -> None:
    permissions.require(user, "dnc_add")
    email = (email or "").strip() or None
    domain = normalize_domain(domain) if domain else None
    if not (email or domain) or not reason.strip():
        raise ActionError("Give an email or a domain, and a reason.")
    try:
        db.execute("INSERT INTO do_not_contact (email, domain, reason, added_by) VALUES (?, ?, ?, ?)",
                   (email, domain, reason, user.id))
    except sqlite3.IntegrityError as exc:
        raise ActionError("Already on the do-not-contact list.") from exc


def remove_dnc(db: Database, user: User, dnc_id: int) -> None:
    permissions.require(user, "dnc_remove")
    db.execute("DELETE FROM do_not_contact WHERE id = ?", (dnc_id,))


def set_role(db: Database, user: User, target_id: str, role: str) -> None:
    permissions.require(user, "manage_settings")
    if role not in {r.value for r in Role}:
        raise ActionError(f"Unknown role {role!r}.")
    db.execute("UPDATE profiles SET role = ? WHERE id = ?", (role, target_id))


def add_user(db: Database, user: User, *, user_id: str, name: str, email: str, role: str) -> None:
    permissions.require(user, "manage_settings")
    try:
        db.execute("INSERT INTO profiles (id, name, email, role) VALUES (?, ?, ?, ?)", (user_id, name, email, role))
    except sqlite3.IntegrityError as exc:
        raise ActionError("A user with that email already exists.") from exc


def set_rule(db: Database, user: User, key: str, value: int) -> None:
    permissions.require(user, "manage_settings")
    db.set_rule(key, value)


def set_catalog(db: Database, user: User, catalog: list[dict]) -> None:
    permissions.require(user, "manage_settings")
    db.set_catalog(catalog)


def config_summary() -> dict:
    cfg = get_config()
    return {"providers": cfg.provider_mode, "db": cfg.db_path, "consultants_can_approve": cfg.consultants_can_approve}
