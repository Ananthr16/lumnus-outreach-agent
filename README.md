# Lumnus outreach agent

Type in a company name. The agent finds teams there that Lumnus Consulting could help. For each team it proposes a project, shows the evidence behind it, and writes a pitch email. A person reviews and approves every email, and a person presses Send in Gmail. **Nothing is ever sent automatically.**

This is the **free scaffolding** build. All data comes from mock providers, so there are no API keys, no network calls and no cost. Every external service sits behind an interface, and a real one can replace the mock later without changing the pipeline, the database or the UI.

| | |
|---|---|
| Stack | Python 3.12+, Streamlit, SQLite locally (schema matches Supabase Postgres) |
| Later | Claude Haiku 5.5 / Sonnet 5.5, Tavily, Hunter, Supabase, Gmail API drafts, Streamlit Community Cloud |
| Design docs | [Stack, data model, demo](https://claude.ai/artifact/E2GRVHp44MrxFusCCucDKz) · [UI, roles, approval](https://claude.ai/artifact/XQwJws6Z17aZeRrbxT2Sct) |

## Run it

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements-dev.txt
python -m outreach.seed --reset --demo   # demo users + Duolingo, Airbnb, Spotify
streamlit run app.py
```

Open http://localhost:8501. Sign-in is mocked for now: use the sidebar to pick who you are. There are five demo users: Morgan (Member), Casey and Riley (Consultants), Avery (Approver) and Jamie (Admin).

Run the tests with `pytest`. There are 46 tests covering the dedupe constraints, the mock pipeline, and every approval and send-gate rule.

### Try the full flow (about 2 minutes)

1. Sign in as **Casey**. Open **Company → Airbnb** and click **Claim this team** on *Business Operations and Growth*.
2. On **Draft review**, claim [3] is yellow (*needs verification*), so Approve stays disabled. Cite a source for it or remove the sentence.
3. Click **Find contact**, then **Submit for approval**.
4. Switch to **Avery** and click **Approve**. To see a draft escalate to 2 approvals, try a VP contact or a UK contact.
5. Switch back to **Casey** and click **Create Gmail draft**. In mock mode this saves a fake draft id and sends nothing. Then click **I pressed Send in Gmail**, which starts the 90-day team cooldown.

## Demo companies

The data is all mock. Team names follow each company's public job-board structure, but the quotes, people and emails are placeholders on example.com.

| Company | Demo case | Notes |
|---|---|---|
| Duolingo | Warm connection | The warm contact in `outreach/seed.py` is a **placeholder**. Replace it with the real person a team member knows. |
| Airbnb | Name only | Has the most evidence, so it's the strongest no-help run. |
| Spotify | Standard run | Tests the second job-board format (Lever) and a thinner job feed. |
| any other name | Name only | Gets deterministic generic research. "Delta" shows the ambiguous-name picker. |

## How it's built

```
app.py                      Streamlit entry: 7 screens in the sidebar
ui/                         One file per screen. Pages read the DB and call services for every write.
outreach/
  services.py               Backend actions (add, claim, edit, submit, approve, override, Gmail draft, ...).
                            Each one checks role + state, then writes and logs. The UI never writes tables.
  gate.py                   can_send(draft_id): cooldown, do-not-contact, duplicates, escalation rules
  permissions.py            Role table from the UI doc (Member, Consultant, Approver, Admin)
  pipeline/                 research -> team discovery -> scoring -> drafting (+ claim verification)
  providers/base.py         Interfaces: Search, JobBoards, Filings, Contacts, LLM, Mail
  providers/mock.py         Free, deterministic mock providers (in use)
  providers/live.py         Stubs for Tavily, Greenhouse/Lever, EDGAR, Hunter, Claude, Gmail (not built yet)
  schema/sqlite.sql         Local schema
  schema/supabase.sql       Same tables for Supabase Postgres (pg_trgm, plpgsql triggers)
  seed.py                   Demo users and companies
tests/                      pytest
```

### Pipeline

Each company becomes one job in the `jobs` table. A run goes through four steps, and each step writes typed rows to the database:

1. **Research**: job boards, filings and news/blog search. These are stored as `signals`, unique per (company, URL).
2. **Team discovery**: the extraction model (Haiku 5.5 later) groups the signals into teams, unique per (company, normalized team name).
3. **Scoring**: plain Python, out of 100. The parts are evidence 30, fit with the service catalog 30, recency 20, source diversity 10 and warm connection 10, and each part comes with a reason.
4. **Drafting**: the drafting model (Sonnet 5.5 later) proposes a project and writes an email with `[n]` claim markers. A claim counts as verified only if its linked source actually contains it. Teams with fewer than 2 signals are scored but not drafted ("Show weak ideas").

If a step fails, the run is marked failed with the step name and no drafts are made. The `runs` table records time, tokens and estimated cost per step for the report's scalability section.

### Data model (10 tables + runs, jobs, settings)

`profiles`, `companies`, `teams`, `contacts`, `signals`, `drafts`, `draft_claims`, `approvals`, `outreach_log`, `do_not_contact`.

The database enforces these dedupe and audit rules, not the UI:

- Company: unique domain and unique `name_key`, so "Airbnb, Inc." and "airbnb" collide.
- Team: unique (company, `team_key`). Near matches show a "possible duplicate" warning. The warning uses pg_trgm in Postgres and difflib locally.
- Contact: unique `lower(email)` across all companies.
- Draft: one open draft per team, enforced by a partial unique index.
- Approval: unique per (draft, version, approver). A trigger blocks self-approval.
- `outreach_log`: append-only. Triggers block UPDATE and DELETE. It is the source of truth for cooldowns.

### Approval rules (from the UI design doc)

- Every email needs 1 approval from someone other than its author.
- An email needs **2 approvals** (at least one from an Approver) when any of these is true:
  - the recipient is VP-level or higher
  - a block was overridden
  - another team at the company is already in conversation
  - the contact is in the EU or UK
  - the email uses another member's warm connection
- Approve stays disabled while any of these is true:
  - a claim still needs verification
  - the contact's email is unverified (a suggested role is fine)
  - a warm mention doesn't yet have the owner's OK
  - the opt-out line is missing
- Editing after approval sends the email back for approval. The approved text is hashed, and the Gmail draft is made only from that exact text.
- An approval expires if no Gmail draft is made within 14 days.
- **Blocks** need an Approver override with a written reason, and the override escalates the email:
  - the team was contacted within 90 days
  - the contact already has another team's open draft
  - another team at the company was contacted in the last 7 days
- **Hard blocks** can't be overridden: do-not-contact, opt-outs, paused drafts.
- When a team replies, every other team at that company pauses. When a contact opts out, their email goes on the do-not-contact list immediately.
- Follow-ups are new drafts and go through the same approval. They are allowed after 7 days, at most 2.

For the class demo, `OUTREACH_CONSULTANTS_CAN_APPROVE=true` lets a Consultant approve drafts they didn't write, so the demo needs only two people. Escalated drafts still need a real Approver.

## Configuration

Settings come from environment variables. All of them default to free mock mode. See `.env.example`.

| Variable | Default | |
|---|---|---|
| `OUTREACH_PROVIDERS` | `mock` | `live` raises "not built yet" until the real providers exist |
| `OUTREACH_DB_PATH` | `data/outreach.db` | |
| `OUTREACH_CONSULTANTS_CAN_APPROVE` | `true` | Demo shortcut |

Admins can change the rules and the service catalog on the **Admin** screen.

## Next steps (paid / real)

1. **Supabase**: create the project, then run `outreach/schema/supabase.sql` in its SQL editor. After that, add a Postgres adapter with the same methods as `outreach/db.py`, or swap `Database` for psycopg.
2. **Auth**: switch to Supabase Auth with Google (or `st.login`), with roles kept in `profiles`. Then add RLS policies that mirror `permissions.py`.
3. **Live providers**: fill in `outreach/providers/live.py` one at a time. Job boards and EDGAR are free and keyless, so do those first. Then Tavily, then Claude. Hunter's free plan has 50 credits, so ration it and allow manual entry. Gmail drafts come last.
4. **Deploy**: Streamlit Community Cloud from this repo, with keys in its Secrets.
