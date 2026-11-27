-- Lumnus outreach agent: Supabase (Postgres 15+) schema.
-- Same tables, columns and dedupe rules as outreach/schema/sqlite.sql.
-- Run it once in the Supabase SQL editor. Not used by the local prototype.
--
-- Differences from SQLite:
--   * timestamptz instead of ISO text, bigint identity ids, jsonb instead of JSON text
--   * pg_trgm for the "possible duplicate team" warning (similarity > 0.6)
--   * plpgsql triggers for self-approval and the append-only log
--   * profiles.id should reference auth.users(id); uncomment once Supabase Auth is on.

create extension if not exists pg_trgm;

-- 1. profiles
create table if not exists profiles (
    id          uuid primary key,  -- references auth.users (id) on delete cascade
    name        text not null,
    email       text not null,
    role        text not null default 'member'
                check (role in ('member', 'consultant', 'approver', 'admin')),
    active      boolean not null default true,
    created_at  timestamptz not null default now()
);
create unique index if not exists profiles_email_uq on profiles (lower(email));

-- 2. companies
create table if not exists companies (
    id                 bigint generated always as identity primary key,
    name               text not null,
    domain             text not null,
    name_key           text not null,
    aliases            jsonb not null default '[]',
    warm_contact_note  text,
    status             text not null default 'new'
                       check (status in ('new', 'researching', 'ready', 'failed')),
    confidence         text,
    created_by         uuid references profiles (id),
    created_at         timestamptz not null default now()
);
create unique index if not exists companies_domain_uq on companies (lower(domain));
create unique index if not exists companies_name_key_uq on companies (name_key);

-- 3. teams
create table if not exists teams (
    id                bigint generated always as identity primary key,
    company_id        bigint not null references companies (id) on delete cascade,
    name              text not null,
    team_key          text not null,
    function          text,
    score             real,
    score_breakdown   jsonb not null default '{}',
    rationale         text,
    claimed_by        uuid references profiles (id),
    claim_expires_at  timestamptz,
    cooldown_until    timestamptz,
    created_at        timestamptz not null default now(),
    unique (company_id, team_key)
);
create index if not exists teams_team_key_trgm on teams using gin (team_key gin_trgm_ops);

-- Near-duplicate team names within a company, for the reviewer warning.
create or replace function similar_teams(p_company_id bigint, p_team_key text, p_threshold real default 0.6)
returns table (id bigint, name text, sim real)
language sql stable as $$
    select t.id, t.name, similarity(t.team_key, p_team_key)
    from teams t
    where t.company_id = p_company_id
      and t.team_key <> p_team_key
      and similarity(t.team_key, p_team_key) > p_threshold
    order by 3 desc;
$$;

-- 4. contacts
create table if not exists contacts (
    id              bigint generated always as identity primary key,
    company_id      bigint not null references companies (id) on delete cascade,
    team_id         bigint references teams (id) on delete set null,
    name            text not null,
    title           text,
    email           text,
    source          text not null check (source in ('hunter', 'manual', 'warm')),
    verified_at     timestamptz,
    region          text,
    seniority       text,
    warm_owner_id   uuid references profiles (id),
    warm_how_known  text,
    created_at      timestamptz not null default now()
);
create unique index if not exists contacts_email_uq on contacts (lower(email)) where email is not null;

-- 5. signals
create table if not exists signals (
    id            bigint generated always as identity primary key,
    company_id    bigint not null references companies (id) on delete cascade,
    team_id       bigint references teams (id) on delete set null,
    kind          text not null check (kind in ('job_post', 'filing', 'press', 'blog', 'search')),
    url           text not null,
    title         text,
    quote         text,
    published_at  timestamptz,
    fetched_at    timestamptz not null default now(),
    unique (company_id, url)
);

-- 6. drafts
create table if not exists drafts (
    id                 bigint generated always as identity primary key,
    team_id            bigint not null references teams (id) on delete cascade,
    contact_id         bigint references contacts (id),
    author_id          uuid references profiles (id),
    project_title      text not null,
    project_summary    text,
    subject            text not null,
    body               text not null,
    ai_subject         text,
    ai_body            text,
    suggested_role     text,
    state              text not null default 'draft'
                       check (state in ('draft', 'awaiting_approval', 'changes_requested', 'approved',
                                        'gmail_draft', 'sent', 'replied', 'no_reply', 'opted_out',
                                        'rejected', 'blocked', 'paused', 'superseded')),
    version            integer not null default 1,
    approvals_needed   integer not null default 1 check (approvals_needed in (1, 2)),
    approved_hash      text,
    approved_at        timestamptz,
    warm_ok_to_mention boolean not null default false,
    follow_up_of       bigint references drafts (id),
    created_at         timestamptz not null default now(),
    updated_at         timestamptz not null default now()
);
create unique index if not exists drafts_one_open_per_team
    on drafts (team_id)
    where state not in ('sent', 'replied', 'no_reply', 'opted_out', 'rejected', 'superseded');

-- 7. draft_claims
create table if not exists draft_claims (
    id          bigint generated always as identity primary key,
    draft_id    bigint not null references drafts (id) on delete cascade,
    marker      integer not null,
    claim_text  text not null,
    signal_id   bigint references signals (id),
    status      text not null default 'needs_verification'
                check (status in ('verified', 'needs_verification', 'removed', 'private_conversation')),
    note        text,
    unique (draft_id, marker)
);

-- 8. approvals
create table if not exists approvals (
    id             bigint generated always as identity primary key,
    draft_id       bigint not null references drafts (id) on delete cascade,
    draft_version  integer not null,
    approver_id    uuid not null references profiles (id),
    decision       text not null check (decision in ('approve', 'request_changes', 'reject')),
    note           text,
    created_at     timestamptz not null default now(),
    unique (draft_id, draft_version, approver_id)
);

create or replace function approvals_block_self() returns trigger
language plpgsql as $$
begin
    if new.approver_id = (select author_id from drafts where id = new.draft_id) then
        raise exception 'self-approval is not allowed';
    end if;
    return new;
end;
$$;
drop trigger if exists approvals_no_self_approval on approvals;
create trigger approvals_no_self_approval
    before insert on approvals
    for each row execute function approvals_block_self();

-- 9. outreach_log (append-only)
create table if not exists outreach_log (
    id                bigint generated always as identity primary key,
    company_id        bigint not null references companies (id),
    team_id           bigint references teams (id),
    contact_id        bigint references contacts (id),
    draft_id          bigint references drafts (id),
    event             text not null check (event in (
                          'claimed', 'submitted', 'approved', 'changes_requested', 'rejected',
                          'override', 'gmail_draft', 'sent', 'replied', 'no_reply', 'bounced',
                          'opted_out', 'paused', 'expired', 'edited_after_approval', 'outside_contact')),
    by_user           uuid references profiles (id),
    reason            text,
    at                timestamptz not null default now(),
    gmail_message_id  text
);
create index if not exists outreach_log_team_event on outreach_log (team_id, event, at);

create or replace function outreach_log_block_change() returns trigger
language plpgsql as $$
begin
    raise exception 'outreach_log is append-only';
end;
$$;
drop trigger if exists outreach_log_no_update on outreach_log;
create trigger outreach_log_no_update before update or delete on outreach_log
    for each row execute function outreach_log_block_change();

-- 10. do_not_contact
create table if not exists do_not_contact (
    id          bigint generated always as identity primary key,
    email       text,
    domain      text,
    reason      text not null,
    added_by    uuid references profiles (id),
    created_at  timestamptz not null default now(),
    check (email is not null or domain is not null)
);
create unique index if not exists dnc_email_uq on do_not_contact (lower(email)) where email is not null;
create unique index if not exists dnc_domain_uq on do_not_contact (lower(domain)) where domain is not null;

-- Supporting tables -------------------------------------------------------

create table if not exists runs (
    id             bigint generated always as identity primary key,
    company_id     bigint not null references companies (id) on delete cascade,
    started_by     uuid references profiles (id),
    provider_mode  text not null,
    status         text not null default 'running' check (status in ('running', 'done', 'failed')),
    failed_step    text,
    error          text,
    steps          jsonb not null default '[]',
    tokens_in      integer not null default 0,
    tokens_out     integer not null default 0,
    search_credits integer not null default 0,
    cost_usd       real not null default 0,
    started_at     timestamptz not null default now(),
    finished_at    timestamptz
);

create table if not exists jobs (
    id           bigint generated always as identity primary key,
    company_id   bigint not null references companies (id) on delete cascade,
    kind         text not null default 'research',
    status       text not null default 'queued' check (status in ('queued', 'running', 'done', 'failed')),
    attempts     integer not null default 0,
    requested_by uuid references profiles (id),
    error        text,
    created_at   timestamptz not null default now(),
    started_at   timestamptz,
    finished_at  timestamptz
);
create unique index if not exists jobs_one_active_per_company
    on jobs (company_id, kind) where status in ('queued', 'running');

create table if not exists settings (
    key    text primary key,
    value  jsonb not null
);

-- TODO when Supabase Auth is enabled: turn on row-level security and add policies
-- mirroring outreach/permissions.py. Until then the app's backend functions enforce roles.
