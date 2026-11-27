"""Dedupe and audit rules enforced by the database itself."""

import sqlite3

import pytest

from outreach.keys import name_key, normalize_domain, team_key


def test_keys():
    assert name_key("Airbnb, Inc.") == name_key("airbnb") == "airbnb"
    assert team_key("The Data Platform Team") == team_key("data platform") == "data platform"
    assert normalize_domain("https://www.Airbnb.com/about") == "airbnb.com"


def _company(db, name="Acme", domain="acme.com"):
    return db.execute("INSERT INTO companies (name, domain, name_key) VALUES (?, ?, ?)", (name, domain, name_key(name)))


def test_company_unique_domain_and_name_key(db):
    _company(db)
    with pytest.raises(sqlite3.IntegrityError):
        _company(db, "Acme Two", "ACME.com")
    with pytest.raises(sqlite3.IntegrityError):
        _company(db, "Acme, Inc.", "acme.io")


def test_team_unique_per_company(db):
    cid = _company(db)
    db.execute("INSERT INTO teams (company_id, name, team_key) VALUES (?, 'Data Team', 'data')", (cid,))
    with pytest.raises(sqlite3.IntegrityError):
        db.execute("INSERT INTO teams (company_id, name, team_key) VALUES (?, 'The Data', 'data')", (cid,))


def test_contact_email_unique_case_insensitive(db):
    cid = _company(db)
    db.execute("INSERT INTO contacts (company_id, name, email, source) VALUES (?, 'A', 'Jane@Acme.com', 'manual')", (cid,))
    with pytest.raises(sqlite3.IntegrityError):
        db.execute("INSERT INTO contacts (company_id, name, email, source) VALUES (?, 'B', 'jane@acme.com', 'manual')",
                   (cid,))


def test_signal_unique_per_company_url(db):
    cid = _company(db)
    db.execute("INSERT INTO signals (company_id, kind, url) VALUES (?, 'blog', 'https://x')", (cid,))
    with pytest.raises(sqlite3.IntegrityError):
        db.execute("INSERT INTO signals (company_id, kind, url) VALUES (?, 'press', 'https://x')", (cid,))


def test_one_open_draft_per_team(db):
    cid = _company(db)
    tid = db.execute("INSERT INTO teams (company_id, name, team_key) VALUES (?, 'Data', 'data')", (cid,))
    sql = "INSERT INTO drafts (team_id, project_title, subject, body, state) VALUES (?, 'p', 's', 'b', ?)"
    db.execute(sql, (tid, "sent"))
    db.execute(sql, (tid, "draft"))
    with pytest.raises(sqlite3.IntegrityError):
        db.execute(sql, (tid, "awaiting_approval"))
    db.execute(sql, (tid, "rejected"))  # closed drafts don't count


def test_self_approval_blocked_by_trigger(db):
    cid = _company(db)
    tid = db.execute("INSERT INTO teams (company_id, name, team_key) VALUES (?, 'Data', 'data')", (cid,))
    did = db.execute("INSERT INTO drafts (team_id, author_id, project_title, subject, body) VALUES "
                     "(?, 'u-casey', 'p', 's', 'b')", (tid,))
    with pytest.raises(sqlite3.IntegrityError, match="self-approval"):
        db.execute("INSERT INTO approvals (draft_id, draft_version, approver_id, decision) VALUES "
                   "(?, 1, 'u-casey', 'approve')", (did,))
    db.execute("INSERT INTO approvals (draft_id, draft_version, approver_id, decision) VALUES "
               "(?, 1, 'u-avery', 'approve')", (did,))


def test_outreach_log_append_only(db):
    cid = _company(db)
    lid = db.execute("INSERT INTO outreach_log (company_id, event) VALUES (?, 'sent')", (cid,))
    with pytest.raises(sqlite3.IntegrityError, match="append-only"):
        db.execute("UPDATE outreach_log SET event = 'replied' WHERE id = ?", (lid,))
    with pytest.raises(sqlite3.IntegrityError, match="append-only"):
        db.execute("DELETE FROM outreach_log WHERE id = ?", (lid,))


def test_dnc_needs_email_or_domain(db):
    with pytest.raises(sqlite3.IntegrityError):
        db.execute("INSERT INTO do_not_contact (reason) VALUES ('x')")


def test_schemas_define_the_same_tables():
    import re
    from pathlib import Path

    base = Path(__file__).parent.parent / "outreach" / "schema"
    lite = set(re.findall(r"CREATE TABLE IF NOT EXISTS (\w+)", (base / "sqlite.sql").read_text()))
    pg = set(re.findall(r"create table if not exists (\w+)", (base / "supabase.sql").read_text()))
    assert lite == pg
    assert {"profiles", "companies", "teams", "contacts", "signals", "drafts", "draft_claims", "approvals",
            "outreach_log", "do_not_contact"} <= lite
