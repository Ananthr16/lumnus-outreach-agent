"""Approval flow and send gate. Nothing auto-sends; every rule from the UI design doc."""

import asyncio
from datetime import timedelta

import pytest

from outreach import services
from outreach.db import iso, now
from outreach.gate import can_send
from outreach.models import ActionError

from .conftest import make_ready, research, top_draft


def test_happy_path_ends_with_a_person_pressing_send(db, providers, users, airbnb):
    casey, avery = users["casey"], users["avery"]
    did = make_ready(db, casey, top_draft(db, airbnb))
    assert services.approval_checks(db, did) == []
    services.submit_for_approval(db, casey, did)
    assert services.approve(db, avery, did) == "approved"
    gid = asyncio.run(services.create_gmail_draft(db, providers, casey, did))
    assert gid in providers.mail.drafts  # a draft in Gmail, not a sent email
    assert db.scalar("SELECT state FROM drafts WHERE id = ?", (did,)) == "gmail_draft"
    assert not db.scalar("SELECT 1 FROM outreach_log WHERE event = 'sent'")
    services.mark_sent(db, casey, did)  # only after the person confirms
    assert db.scalar("SELECT cooldown_until FROM teams WHERE id = (SELECT team_id FROM drafts WHERE id = ?)", (did,))


def test_no_self_approval(db, users, airbnb):
    avery = users["avery"]
    did = make_ready(db, avery, top_draft(db, airbnb))
    services.submit_for_approval(db, avery, did)
    with pytest.raises(ActionError, match="didn't write"):
        services.approve(db, avery, did)


def test_member_cannot_claim_or_approve(db, users, airbnb):
    did = top_draft(db, airbnb)
    team_id = db.scalar("SELECT team_id FROM drafts WHERE id = ?", (did,))
    with pytest.raises(ActionError):
        services.claim_team(db, users["member"], team_id)
    with pytest.raises(ActionError):
        services.approve(db, users["member"], did)


def test_admin_cannot_approve(db, users, airbnb):
    did = make_ready(db, users["casey"], top_draft(db, airbnb))
    services.submit_for_approval(db, users["casey"], did)
    with pytest.raises(ActionError):
        services.approve(db, users["jamie"], did)


def test_claim_locks_team(db, users, airbnb):
    did = top_draft(db, airbnb)
    team_id = db.scalar("SELECT team_id FROM drafts WHERE id = ?", (did,))
    services.claim_team(db, users["casey"], team_id)
    with pytest.raises(ActionError, match="Claimed by"):
        services.claim_team(db, users["riley"], team_id)
    with pytest.raises(ActionError):
        services.edit_draft(db, users["riley"], did, "x", "y")


def test_unverified_claim_blocks_approval(db, users, airbnb):
    casey = users["casey"]
    did = top_draft(db, airbnb)
    services.claim_team(db, casey, db.scalar("SELECT team_id FROM drafts WHERE id = ?", (did,)))
    services.set_contact(db, casey, did, name="L", title="t", email="l@example.com", verified=True)
    services.submit_for_approval(db, casey, did)
    with pytest.raises(ActionError, match="need verification"):
        services.approve(db, users["avery"], did)


def test_citing_a_source_verifies_a_claim(db, users, airbnb):
    casey = users["casey"]
    did = top_draft(db, airbnb)
    services.claim_team(db, casey, db.scalar("SELECT team_id FROM drafts WHERE id = ?", (did,)))
    claim = db.one("SELECT * FROM draft_claims WHERE draft_id = ? AND status = 'needs_verification'", (did,))
    sig = db.scalar("SELECT id FROM signals WHERE company_id = ? LIMIT 1", (airbnb,))
    services.resolve_claim(db, casey, claim["id"], "cite", signal_id=sig)
    assert db.scalar("SELECT status FROM draft_claims WHERE id = ?", (claim["id"],)) == "verified"


def test_removing_a_claim_drops_its_sentence(db, users, airbnb):
    casey = users["casey"]
    did = top_draft(db, airbnb)
    services.claim_team(db, casey, db.scalar("SELECT team_id FROM drafts WHERE id = ?", (did,)))
    claim = db.one("SELECT * FROM draft_claims WHERE draft_id = ? AND status = 'needs_verification'", (did,))
    services.resolve_claim(db, casey, claim["id"], "remove")
    assert f"[{claim['marker']}]" not in db.scalar("SELECT body FROM drafts WHERE id = ?", (did,))


def test_hand_written_marker_needs_verification(db, users, airbnb):
    casey = users["casey"]
    did = make_ready(db, casey, top_draft(db, airbnb))
    body = db.scalar("SELECT body FROM drafts WHERE id = ?", (did,)) + "\nYou also won an award [9]."
    services.edit_draft(db, casey, did, "s", body)
    assert db.scalar("SELECT status FROM draft_claims WHERE draft_id = ? AND marker = 9", (did,)) == "needs_verification"


def test_edit_after_approval_needs_reapproval(db, providers, users, airbnb):
    casey, avery = users["casey"], users["avery"]
    did = make_ready(db, casey, top_draft(db, airbnb))
    services.submit_for_approval(db, casey, did)
    services.approve(db, avery, did)
    d = db.one("SELECT * FROM drafts WHERE id = ?", (did,))
    services.edit_draft(db, casey, did, d["subject"] + "!", d["body"])
    d2 = db.one("SELECT * FROM drafts WHERE id = ?", (did,))
    assert d2["state"] == "awaiting_approval" and d2["version"] == d["version"] + 1 and d2["approved_hash"] is None
    with pytest.raises(ActionError):
        asyncio.run(services.create_gmail_draft(db, providers, casey, did))
    assert services.approve(db, avery, did) == "approved"


def test_tampered_text_is_refused_at_gmail(db, providers, users, airbnb):
    casey = users["casey"]
    did = make_ready(db, casey, top_draft(db, airbnb))
    services.submit_for_approval(db, casey, did)
    services.approve(db, users["avery"], did)
    db.execute("UPDATE drafts SET body = body || ' extra' WHERE id = ?", (did,))  # bypassing the backend
    with pytest.raises(ActionError, match="changed after approval"):
        asyncio.run(services.create_gmail_draft(db, providers, casey, did))


def test_approval_expires_after_14_days(db, users, airbnb):
    casey = users["casey"]
    did = make_ready(db, casey, top_draft(db, airbnb))
    services.submit_for_approval(db, casey, did)
    services.approve(db, users["avery"], did)
    db.execute("UPDATE drafts SET approved_at = ? WHERE id = ?", (iso(now() - timedelta(days=15)), did))
    assert services.expire_stale_approvals(db) == 1
    assert db.scalar("SELECT state FROM drafts WHERE id = ?", (did,)) == "awaiting_approval"


def test_senior_recipient_needs_two_approvals_one_from_an_approver(db, users, airbnb):
    casey, riley, avery = users["casey"], users["riley"], users["avery"]
    did = make_ready(db, casey, top_draft(db, airbnb), seniority="vp")
    services.submit_for_approval(db, casey, did)
    assert db.scalar("SELECT approvals_needed FROM drafts WHERE id = ?", (did,)) == 2
    assert services.approve(db, riley, did) == "awaiting_approval"  # consultant approval counts once
    assert services.approve(db, avery, did) == "approved"


def test_two_consultant_approvals_are_not_enough_when_escalated(db, users, airbnb):
    casey, riley = users["casey"], users["riley"]
    db.execute("INSERT INTO profiles (id, name, email, role) VALUES ('u-x', 'X', 'x@l.example', 'consultant')")
    x = services.get_user(db, "u-x")
    did = make_ready(db, casey, top_draft(db, airbnb), region="GB")
    services.submit_for_approval(db, casey, did)
    services.approve(db, riley, did)
    assert services.approve(db, x, did) == "awaiting_approval"


def test_team_cooldown_blocks_and_override_escalates(db, providers, users, airbnb):
    casey, avery = users["casey"], users["avery"]
    did = top_draft(db, airbnb)
    team_id = db.scalar("SELECT team_id FROM drafts WHERE id = ?", (did,))
    services.log_outside_contact(db, users["member"], team_id, "Emailed them from a personal account last week")
    make_ready(db, casey, did)
    gate = can_send(db, did)
    assert not gate.allowed and gate.blocks
    with pytest.raises(ActionError, match="Blocked"):
        services.submit_for_approval(db, casey, did)
    with pytest.raises(ActionError):
        services.override_block(db, casey, did, "please")  # consultants can't override
    services.override_block(db, avery, did, "They asked us to follow up")
    gate = can_send(db, did)
    assert gate.allowed and gate.overridden and gate.approvals_needed == 2


def test_do_not_contact_is_a_hard_block(db, users, airbnb):
    casey, avery = users["casey"], users["avery"]
    did = make_ready(db, casey, top_draft(db, airbnb), email="nope@example.com")
    services.add_dnc(db, users["member"], email="NOPE@example.com", reason="Asked us to stop")
    assert can_send(db, did).hard_blocks
    with pytest.raises(ActionError):
        services.submit_for_approval(db, casey, did)
    with pytest.raises(ActionError):
        services.override_block(db, avery, did, "but")
    with pytest.raises(ActionError):
        services.remove_dnc(db, users["member"], 1)


def test_same_contact_two_teams_blocked(db, users, airbnb):
    casey = users["casey"]
    drafts = db.all("SELECT d.id FROM drafts d JOIN teams t ON t.id = d.team_id WHERE t.company_id = ? "
                    "ORDER BY t.score DESC", (airbnb,))
    a, b = drafts[0]["id"], drafts[1]["id"]
    make_ready(db, casey, a, email="same@example.com")
    make_ready(db, casey, b, email="same@example.com")
    assert any("already the contact" in x for x in can_send(db, b).blocks)


def test_reply_pauses_other_teams_and_opt_out_adds_dnc(db, providers, users, airbnb):
    casey, avery = users["casey"], users["avery"]
    drafts = db.all("SELECT d.id FROM drafts d JOIN teams t ON t.id = d.team_id WHERE t.company_id = ? "
                    "ORDER BY t.score DESC", (airbnb,))
    a, b = drafts[0]["id"], drafts[1]["id"]
    make_ready(db, casey, a)
    services.submit_for_approval(db, casey, a)
    services.approve(db, avery, a)
    asyncio.run(services.create_gmail_draft(db, providers, casey, a))
    services.mark_sent(db, casey, a)
    services.log_outcome(db, casey, a, "replied")
    assert db.scalar("SELECT state FROM drafts WHERE id = ?", (b,)) == "paused"


def test_opt_out_adds_to_dnc(db, providers, users, airbnb):
    casey = users["casey"]
    a = make_ready(db, casey, top_draft(db, airbnb), email="bye@example.com")
    services.submit_for_approval(db, casey, a)
    services.approve(db, users["avery"], a)
    asyncio.run(services.create_gmail_draft(db, providers, casey, a))
    services.mark_sent(db, casey, a)
    services.log_outcome(db, casey, a, "opted_out")
    assert db.scalar("SELECT 1 FROM do_not_contact WHERE email = 'bye@example.com'")


def test_warm_mention_needs_owner_consent(db, providers, users, duolingo):
    casey, riley = users["casey"], users["riley"]  # Casey knows the warm contact
    did = db.scalar("SELECT id FROM drafts WHERE contact_id IS NOT NULL")
    services.claim_team(db, riley, db.scalar("SELECT team_id FROM drafts WHERE id = ?", (did,)))
    for c in db.all("SELECT id FROM draft_claims WHERE draft_id = ? AND status = 'needs_verification'", (did,)):
        services.resolve_claim(db, riley, c["id"], "remove")
    assert any("OK being mentioned" in p for p in services.approval_checks(db, did))
    with pytest.raises(ActionError):
        services.set_warm_ok(db, riley, did, True)
    services.set_warm_ok(db, casey, did, True)
    assert not any("OK being mentioned" in p for p in services.approval_checks(db, did))
    assert any("warm connection that belongs" in e for e in can_send(db, did).escalations)


def test_no_contact_can_be_approved_to_a_role_but_not_sent(db, providers, users, airbnb):
    casey = users["casey"]
    did = top_draft(db, airbnb)
    services.claim_team(db, casey, db.scalar("SELECT team_id FROM drafts WHERE id = ?", (did,)))
    for c in db.all("SELECT id FROM draft_claims WHERE draft_id = ? AND status = 'needs_verification'", (did,)):
        services.resolve_claim(db, casey, c["id"], "remove")
    services.submit_for_approval(db, casey, did)
    assert services.approve(db, users["avery"], did) == "approved"
    with pytest.raises(ActionError, match="verified email"):
        asyncio.run(services.create_gmail_draft(db, providers, casey, did))


def test_find_contact_uses_provider(db, providers, users, airbnb):
    casey = users["casey"]
    did = top_draft(db, airbnb)
    services.claim_team(db, casey, db.scalar("SELECT team_id FROM drafts WHERE id = ?", (did,)))
    cid = asyncio.run(services.find_contact(db, providers, casey, did))
    assert cid and providers.contacts.credits_used == 1


def test_only_admin_manages_roles(db, users):
    with pytest.raises(ActionError):
        services.set_role(db, users["avery"], "u-member", "approver")
    services.set_role(db, users["jamie"], "u-member", "consultant")
    assert services.get_user(db, "u-member").role == "consultant"


def test_follow_up_waits_and_is_a_new_draft(db, providers, users, airbnb):
    casey = users["casey"]
    did = make_ready(db, casey, top_draft(db, airbnb))
    services.submit_for_approval(db, casey, did)
    services.approve(db, users["avery"], did)
    asyncio.run(services.create_gmail_draft(db, providers, casey, did))
    services.mark_sent(db, casey, did)
    with pytest.raises(ActionError, match="Wait"):
        services.create_follow_up(db, casey, did)
    db.conn.execute("DROP TRIGGER outreach_log_no_update")  # test-only: backdate the send
    db.execute("UPDATE outreach_log SET at = ? WHERE draft_id = ? AND event = 'sent'",
               (iso(now() - timedelta(days=8)), did))
    new_id = services.create_follow_up(db, casey, did)
    assert db.scalar("SELECT follow_up_of FROM drafts WHERE id = ?", (new_id,)) == did
    gate = can_send(db, new_id)
    assert not any("cooldown" in b for b in gate.blocks)  # its own first email doesn't block it


def test_name_only_case_research_helper(db, providers, users):
    assert research(db, providers, users["member"], "Globex", "globex.com")
