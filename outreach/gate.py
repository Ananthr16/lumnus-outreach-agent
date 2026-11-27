"""can_send(draft_id): the one gate every approve and send path calls.

Blocks (an Approver may override with a written reason, which escalates the draft):
  * the team had a 'sent' (or logged outside contact) in the last 90 days
  * the contact already has an open draft on another team
  * another team at this company was contacted in the last 7 days (one new team per company per week)
Hard blocks (never overridable):
  * the contact's email, the contact's domain, or the company's domain is on do_not_contact
  * the draft is Blocked or Paused
Escalations (a second approval, from an Approver):
  * VP, C-level or founder recipient
  * a block was overridden
  * another team at the same company already has an open conversation
  * the contact is in the EU or UK
  * the draft uses a warm connection that belongs to someone other than the author
"""

from __future__ import annotations

from .config import EU_UK_REGIONS, SENIOR_LEVELS
from .db import Database, days_ago
from .models import CLOSED_STATES, GateResult

ACTIVE_STATES = ("awaiting_approval", "approved", "gmail_draft", "sent", "replied")
_CLOSED_SQL = ",".join(f"'{s.value}'" for s in CLOSED_STATES)


def _chain_ids(db: Database, draft_id: int) -> list[int]:
    """This draft plus the drafts it follows up on, so a follow-up isn't blocked by its own first email."""
    ids, current = [], draft_id
    while current:
        ids.append(current)
        current = db.scalar("SELECT follow_up_of FROM drafts WHERE id = ?", (current,))
    return ids


def can_send(db: Database, draft_id: int) -> GateResult:
    d = db.one(
        "SELECT d.*, t.company_id, t.name AS team_name, c.domain AS company_domain FROM drafts d "
        "JOIN teams t ON t.id = d.team_id JOIN companies c ON c.id = t.company_id WHERE d.id = ?", (draft_id,))
    if d is None:
        raise ValueError(f"No draft {draft_id}")
    contact = db.one("SELECT * FROM contacts WHERE id = ?", (d["contact_id"],)) if d["contact_id"] else None
    res = GateResult(allowed=True)
    chain = _chain_ids(db, draft_id)
    chain_sql = ",".join(str(i) for i in chain)

    # --- blocks ----------------------------------------------------------
    cooldown = db.rule("team_cooldown_days")
    last = db.one(
        f"SELECT l.at, p.name FROM outreach_log l LEFT JOIN profiles p ON p.id = l.by_user "
        f"WHERE l.team_id = ? AND l.event IN ('sent', 'outside_contact') AND l.at >= ? "
        f"AND (l.draft_id IS NULL OR l.draft_id NOT IN ({chain_sql})) ORDER BY l.at DESC LIMIT 1",
        (d["team_id"], days_ago(cooldown)))
    if last:
        res.blocks.append(f"{d['team_name']} was contacted on {last['at'][:10]} by {last['name'] or 'someone'} "
                          f"(within the {cooldown}-day cooldown).")

    if contact and contact["email"]:
        other = db.one(
            f"SELECT t.name FROM drafts d2 JOIN teams t ON t.id = d2.team_id WHERE d2.contact_id = ? "
            f"AND d2.id <> ? AND d2.team_id <> ? AND d2.state NOT IN ({_CLOSED_SQL}) LIMIT 1",
            (contact["id"], draft_id, d["team_id"]))
        if other:
            res.blocks.append(f"{contact['name']} is already the contact for {other['name']}.")

    week = db.one(
        "SELECT t.name, l.at FROM outreach_log l JOIN teams t ON t.id = l.team_id WHERE l.company_id = ? "
        "AND l.team_id <> ? AND l.event = 'sent' AND l.at >= ? ORDER BY l.at DESC LIMIT 1",
        (d["company_id"], d["team_id"], days_ago(7)))
    cap = db.rule("new_teams_per_company_per_week")
    if week and cap <= 1:
        res.blocks.append(f"{week['name']} at this company was contacted on {week['at'][:10]}; "
                          f"the cap is {cap} new team per company per week.")

    # --- hard blocks -----------------------------------------------------
    domains = {d["company_domain"].lower()}
    if contact and contact["email"] and "@" in contact["email"]:
        domains.add(contact["email"].split("@", 1)[1].lower())
        if db.scalar("SELECT 1 FROM do_not_contact WHERE lower(email) = lower(?)", (contact["email"],)):
            res.hard_blocks.append(f"{contact['email']} is on the do-not-contact list.")
    for dom in domains:
        if db.scalar("SELECT 1 FROM do_not_contact WHERE lower(domain) = ?", (dom,)):
            res.hard_blocks.append(f"The domain {dom} is on the do-not-contact list.")
    if d["state"] in ("blocked", "paused"):
        res.hard_blocks.append(f"This draft is {d['state']}.")

    # --- escalations -----------------------------------------------------
    if contact and (contact["seniority"] or "").lower() in SENIOR_LEVELS:
        res.escalations.append(f"Recipient is senior ({contact['seniority']}).")
    if db.scalar("SELECT 1 FROM outreach_log WHERE draft_id = ? AND event = 'override'", (draft_id,)):
        res.overridden = True
        res.escalations.append("A block was overridden.")
    placeholders = ",".join("?" for _ in ACTIVE_STATES)
    other_active = db.one(
        f"SELECT t.name FROM drafts d2 JOIN teams t ON t.id = d2.team_id WHERE t.company_id = ? "
        f"AND d2.team_id <> ? AND d2.state IN ({placeholders}) LIMIT 1",
        (d["company_id"], d["team_id"], *ACTIVE_STATES))
    if other_active:
        res.escalations.append(f"Another team at this company ({other_active['name']}) is already in conversation.")
    if contact and (contact["region"] or "").upper() in EU_UK_REGIONS:
        res.escalations.append(f"Contact is in the EU or UK ({contact['region']}).")
    if contact and contact["source"] == "warm" and contact["warm_owner_id"] and d["author_id"] \
            and contact["warm_owner_id"] != d["author_id"]:
        res.escalations.append("Uses a warm connection that belongs to another member.")

    res.allowed = not res.hard_blocks and (not res.blocks or res.overridden)
    return res
