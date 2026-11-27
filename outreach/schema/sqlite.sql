-- Lumnus outreach agent: local SQLite schema.
-- Mirrors outreach/schema/supabase.sql table for table and column for column,
-- so moving to Supabase Postgres is a connection change, not a redesign.
-- Timestamps are ISO-8601 UTC text here and timestamptz in Postgres.

PRAGMA foreign_keys = ON;

-- 1. profiles: one row per login. Roles stack: member < consultant < approver; admin is separate.
CREATE TABLE IF NOT EXISTS profiles (
    id          TEXT PRIMARY KEY,               -- Supabase Auth user id (uuid) in production
    name        TEXT NOT NULL,
    email       TEXT NOT NULL,
    role        TEXT NOT NULL DEFAULT 'member'
                CHECK (role IN ('member', 'consultant', 'approver', 'admin')),
    active      INTEGER NOT NULL DEFAULT 1,
    created_at  TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
);
CREATE UNIQUE INDEX IF NOT EXISTS profiles_email_uq ON profiles (lower(email));

-- 2. companies: keyed on web domain; name_key catches "Airbnb, Inc." vs "airbnb".
CREATE TABLE IF NOT EXISTS companies (
    id                 INTEGER PRIMARY KEY,
    name               TEXT NOT NULL,
    domain             TEXT NOT NULL,
    name_key           TEXT NOT NULL,
    aliases            TEXT NOT NULL DEFAULT '[]',   -- JSON list of other names / tickers / CIK
    warm_contact_note  TEXT,
    status             TEXT NOT NULL DEFAULT 'new'
                       CHECK (status IN ('new', 'researching', 'ready', 'failed')),
    confidence         TEXT,                          -- High / Medium / Low (careers + news only)
    created_by         TEXT REFERENCES profiles (id),
    created_at         TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
);
CREATE UNIQUE INDEX IF NOT EXISTS companies_domain_uq ON companies (lower(domain));
CREATE UNIQUE INDEX IF NOT EXISTS companies_name_key_uq ON companies (name_key);

-- 3. teams: unique per (company, normalized team name).
CREATE TABLE IF NOT EXISTS teams (
    id                INTEGER PRIMARY KEY,
    company_id        INTEGER NOT NULL REFERENCES companies (id) ON DELETE CASCADE,
    name              TEXT NOT NULL,
    team_key          TEXT NOT NULL,
    function          TEXT,
    score             REAL,
    score_breakdown   TEXT NOT NULL DEFAULT '{}',    -- JSON {part: {"score": n, "reason": "..."}}
    rationale         TEXT,
    claimed_by        TEXT REFERENCES profiles (id),
    claim_expires_at  TEXT,
    cooldown_until    TEXT,
    created_at        TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    UNIQUE (company_id, team_key)
);

-- 4. contacts: one row per email across all companies.
CREATE TABLE IF NOT EXISTS contacts (
    id           INTEGER PRIMARY KEY,
    company_id   INTEGER NOT NULL REFERENCES companies (id) ON DELETE CASCADE,
    team_id      INTEGER REFERENCES teams (id) ON DELETE SET NULL,
    name         TEXT NOT NULL,
    title        TEXT,
    email        TEXT,
    source       TEXT NOT NULL CHECK (source IN ('hunter', 'manual', 'warm')),
    verified_at  TEXT,
    region       TEXT,                     -- ISO country code; EU/UK triggers a second approval
    seniority    TEXT,                     -- e.g. 'ic', 'manager', 'director', 'vp', 'c_level', 'founder'
    warm_owner_id TEXT REFERENCES profiles (id),   -- member who knows this person, if warm
    warm_how_known TEXT,
    created_at   TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
);
CREATE UNIQUE INDEX IF NOT EXISTS contacts_email_uq ON contacts (lower(email)) WHERE email IS NOT NULL;

-- 5. signals: evidence the agent found. One row per URL per company.
CREATE TABLE IF NOT EXISTS signals (
    id            INTEGER PRIMARY KEY,
    company_id    INTEGER NOT NULL REFERENCES companies (id) ON DELETE CASCADE,
    team_id       INTEGER REFERENCES teams (id) ON DELETE SET NULL,
    kind          TEXT NOT NULL CHECK (kind IN ('job_post', 'filing', 'press', 'blog', 'search')),
    url           TEXT NOT NULL,
    title         TEXT,
    quote         TEXT,
    published_at  TEXT,
    fetched_at    TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    UNIQUE (company_id, url)
);

-- 6. drafts: the proposed project lives here, so a team can get a new pitch later.
CREATE TABLE IF NOT EXISTS drafts (
    id                 INTEGER PRIMARY KEY,
    team_id            INTEGER NOT NULL REFERENCES teams (id) ON DELETE CASCADE,
    contact_id         INTEGER REFERENCES contacts (id),
    author_id          TEXT REFERENCES profiles (id),   -- set when a consultant claims the team
    project_title      TEXT NOT NULL,
    project_summary    TEXT,
    subject            TEXT NOT NULL,
    body               TEXT NOT NULL,
    ai_subject         TEXT,                            -- original AI text, for "show AI original / diff"
    ai_body            TEXT,
    suggested_role     TEXT,                            -- used when no verified contact
    state              TEXT NOT NULL DEFAULT 'draft'
                       CHECK (state IN ('draft', 'awaiting_approval', 'changes_requested', 'approved',
                                        'gmail_draft', 'sent', 'replied', 'no_reply', 'opted_out',
                                        'rejected', 'blocked', 'paused', 'superseded')),
    version            INTEGER NOT NULL DEFAULT 1,
    approvals_needed   INTEGER NOT NULL DEFAULT 1 CHECK (approvals_needed IN (1, 2)),
    approved_hash      TEXT,                            -- sha256 of the approved subject+body
    approved_at        TEXT,
    warm_ok_to_mention INTEGER NOT NULL DEFAULT 0,
    follow_up_of       INTEGER REFERENCES drafts (id),
    created_at         TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    updated_at         TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
);
-- One open draft per team. "Closed" states are listed here and in outreach/models.py CLOSED_STATES.
CREATE UNIQUE INDEX IF NOT EXISTS drafts_one_open_per_team
    ON drafts (team_id)
    WHERE state NOT IN ('sent', 'replied', 'no_reply', 'opted_out', 'rejected', 'superseded');

-- 7. draft_claims: every factual claim in a draft links to a signal, or is flagged.
CREATE TABLE IF NOT EXISTS draft_claims (
    id          INTEGER PRIMARY KEY,
    draft_id    INTEGER NOT NULL REFERENCES drafts (id) ON DELETE CASCADE,
    marker      INTEGER NOT NULL,                       -- the [n] in the email body
    claim_text  TEXT NOT NULL,
    signal_id   INTEGER REFERENCES signals (id),
    status      TEXT NOT NULL DEFAULT 'needs_verification'
                CHECK (status IN ('verified', 'needs_verification', 'removed', 'private_conversation')),
    note        TEXT,
    UNIQUE (draft_id, marker)
);

-- 8. approvals: one decision per approver per draft version. Self-approval blocked by trigger.
CREATE TABLE IF NOT EXISTS approvals (
    id             INTEGER PRIMARY KEY,
    draft_id       INTEGER NOT NULL REFERENCES drafts (id) ON DELETE CASCADE,
    draft_version  INTEGER NOT NULL,
    approver_id    TEXT NOT NULL REFERENCES profiles (id),
    decision       TEXT NOT NULL CHECK (decision IN ('approve', 'request_changes', 'reject')),
    note           TEXT,
    created_at     TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    UNIQUE (draft_id, draft_version, approver_id)
);
CREATE TRIGGER IF NOT EXISTS approvals_no_self_approval
BEFORE INSERT ON approvals
WHEN NEW.approver_id = (SELECT author_id FROM drafts WHERE id = NEW.draft_id)
BEGIN
    SELECT RAISE(ABORT, 'self-approval is not allowed');
END;

-- 9. outreach_log: append-only. Source of truth for cooldowns and the company timeline.
CREATE TABLE IF NOT EXISTS outreach_log (
    id                INTEGER PRIMARY KEY,
    company_id        INTEGER NOT NULL REFERENCES companies (id),
    team_id           INTEGER REFERENCES teams (id),
    contact_id        INTEGER REFERENCES contacts (id),
    draft_id          INTEGER REFERENCES drafts (id),
    event             TEXT NOT NULL CHECK (event IN (
                          'claimed', 'submitted', 'approved', 'changes_requested', 'rejected',
                          'override', 'gmail_draft', 'sent', 'replied', 'no_reply', 'bounced',
                          'opted_out', 'paused', 'expired', 'edited_after_approval', 'outside_contact')),
    by_user           TEXT REFERENCES profiles (id),
    reason            TEXT,
    at                TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    gmail_message_id  TEXT
);
CREATE INDEX IF NOT EXISTS outreach_log_team_event ON outreach_log (team_id, event, at);
CREATE TRIGGER IF NOT EXISTS outreach_log_no_update
BEFORE UPDATE ON outreach_log
BEGIN
    SELECT RAISE(ABORT, 'outreach_log is append-only');
END;
CREATE TRIGGER IF NOT EXISTS outreach_log_no_delete
BEFORE DELETE ON outreach_log
BEGIN
    SELECT RAISE(ABORT, 'outreach_log is append-only');
END;

-- 10. do_not_contact: checked by the send gate. Either an email or a whole domain.
CREATE TABLE IF NOT EXISTS do_not_contact (
    id          INTEGER PRIMARY KEY,
    email       TEXT,
    domain      TEXT,
    reason      TEXT NOT NULL,
    added_by    TEXT REFERENCES profiles (id),
    created_at  TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    CHECK (email IS NOT NULL OR domain IS NOT NULL)
);
CREATE UNIQUE INDEX IF NOT EXISTS dnc_email_uq ON do_not_contact (lower(email)) WHERE email IS NOT NULL;
CREATE UNIQUE INDEX IF NOT EXISTS dnc_domain_uq ON do_not_contact (lower(domain)) WHERE domain IS NOT NULL;

-- Supporting tables -------------------------------------------------------

-- runs: time and cost per company run (for the scalability section of the report).
CREATE TABLE IF NOT EXISTS runs (
    id            INTEGER PRIMARY KEY,
    company_id    INTEGER NOT NULL REFERENCES companies (id) ON DELETE CASCADE,
    started_by    TEXT REFERENCES profiles (id),
    provider_mode TEXT NOT NULL,                    -- 'mock' or 'live'
    status        TEXT NOT NULL DEFAULT 'running' CHECK (status IN ('running', 'done', 'failed')),
    failed_step   TEXT,
    error         TEXT,
    steps         TEXT NOT NULL DEFAULT '[]',       -- JSON [{step, seconds, tokens_in, tokens_out, cost_usd}]
    tokens_in     INTEGER NOT NULL DEFAULT 0,
    tokens_out    INTEGER NOT NULL DEFAULT 0,
    search_credits INTEGER NOT NULL DEFAULT 0,
    cost_usd      REAL NOT NULL DEFAULT 0,
    started_at    TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    finished_at   TEXT
);

-- jobs: simple queue. One 'research' job per company; worked by an asyncio task in the app.
CREATE TABLE IF NOT EXISTS jobs (
    id           INTEGER PRIMARY KEY,
    company_id   INTEGER NOT NULL REFERENCES companies (id) ON DELETE CASCADE,
    kind         TEXT NOT NULL DEFAULT 'research',
    status       TEXT NOT NULL DEFAULT 'queued' CHECK (status IN ('queued', 'running', 'done', 'failed')),
    attempts     INTEGER NOT NULL DEFAULT 0,
    requested_by TEXT REFERENCES profiles (id),
    error        TEXT,
    created_at   TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    started_at   TEXT,
    finished_at  TEXT
);
CREATE UNIQUE INDEX IF NOT EXISTS jobs_one_active_per_company
    ON jobs (company_id, kind) WHERE status IN ('queued', 'running');

-- settings: rules and the service catalog, editable on the Admin screen.
CREATE TABLE IF NOT EXISTS settings (
    key    TEXT PRIMARY KEY,
    value  TEXT NOT NULL                             -- JSON
);
