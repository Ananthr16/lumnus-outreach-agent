"""Mock data for the three demo companies, plus a generator for any other name.

EVERYTHING HERE IS MADE UP for the scaffolding. Team names follow the public job-board
structure noted in the stack decision doc, but the roles, quotes, people and emails are
placeholders. URLs point at example.com so nothing can be mistaken for real evidence.
Live providers replace all of this.
"""

from __future__ import annotations

import hashlib

from .base import CompanyCandidate, Evidence, FoundContact

M = "https://example.com/mock"

DEMO: dict[str, dict] = {
    "duolingo": {
        "candidate": CompanyCandidate("Duolingo", "duolingo.com", "Language-learning app (NASDAQ: DUOL)"),
        "public": True,
        "jobs": [
            Evidence("job_post", f"{M}/duolingo/jobs/det-research", "Assessment Research Scientist, Duolingo English Test",
                     "The Duolingo English Test team is growing acceptance of the test among university admissions offices.",
                     "2026-11-02", "Duolingo English Test"),
            Evidence("job_post", f"{M}/duolingo/jobs/det-partnerships", "Partnerships Manager, Higher Education",
                     "Own relationships with admissions teams at universities in the United States.",
                     "2026-10-20", "Duolingo English Test"),
            Evidence("job_post", f"{M}/duolingo/jobs/mktg-campus", "Social Marketing Lead",
                     "Grow Duolingo's presence with Gen Z learners on campus and on social.",
                     "2026-10-28", "Marketing and Communications"),
            Evidence("job_post", f"{M}/duolingo/jobs/mktg-brand", "Brand Marketing Manager",
                     "Plan and measure brand campaigns aimed at students and young adults.",
                     "2026-11-10", "Marketing and Communications"),
            Evidence("job_post", f"{M}/duolingo/jobs/biz-ops", "Business Operations Analyst",
                     "Analyze subscription funnels and build dashboards for leadership.",
                     "2026-09-15", "Business"),
        ],
        "filings": [
            Evidence("filing", f"{M}/duolingo/10-k-2025", "Form 10-K (mock excerpt)",
                     "We continue to invest in the Duolingo English Test and its acceptance by institutions.",
                     "2026-02-27", "Duolingo English Test"),
        ],
        "press": [
            Evidence("blog", f"{M}/duolingo/blog/students", "Blog: how students use Duolingo (mock)",
                     "Students are among our most engaged learners during the school year.",
                     "2026-08-30", "Marketing and Communications"),
        ],
        "functions": {"Duolingo English Test": "Assessment / product", "Marketing and Communications": "Marketing",
                      "Business": "Business operations"},
        "contacts": {
            "Marketing and Communications": FoundContact("Alex Rivera (mock)", "Head of Social Marketing",
                                                         "alex.rivera@example.com", True, "US", "director"),
            "Business": FoundContact("Sam Lee (mock)", "VP, Business Operations", "sam.lee@example.com", True, "US", "vp"),
        },
    },
    "airbnb": {
        "candidate": CompanyCandidate("Airbnb", "airbnb.com", "Short-stay marketplace (NASDAQ: ABNB)"),
        "public": True,
        "jobs": [
            Evidence("job_post", f"{M}/airbnb/jobs/bizops-growth", "Business Operations and Growth Lead",
                     "Drive supply growth and host acquisition in emerging and mid-size markets.",
                     "2026-11-05", "Business Operations and Growth"),
            Evidence("job_post", f"{M}/airbnb/jobs/bizops-analyst", "Growth Analyst, Experiences",
                     "Size the market for Experiences in new cities and recommend where to launch.",
                     "2026-10-12", "Business Operations and Growth"),
            Evidence("job_post", f"{M}/airbnb/jobs/campaign", "Campaign Manager",
                     "Launch and measure marketing campaigns for new guest segments.",
                     "2026-11-01", "Marketing"),
            Evidence("job_post", f"{M}/airbnb/jobs/aircover", "AirCover Claims Operations Specialist",
                     "Improve the speed and consistency of AirCover claims handling.",
                     "2026-10-25", "AirCover Claims"),
            Evidence("job_post", f"{M}/airbnb/jobs/aircover-2", "Claims Process Analyst",
                     "Find the bottlenecks in the claims process and propose fixes.",
                     "2026-11-12", "AirCover Claims"),
        ],
        "filings": [
            Evidence("filing", f"{M}/airbnb/10-k-2025", "Form 10-K (mock excerpt)",
                     "Growing supply in under-served markets remains a priority.", "2026-02-14",
                     "Business Operations and Growth"),
        ],
        "press": [
            Evidence("press", f"{M}/airbnb/news/experiences", "Newsroom: Experiences expands (mock)",
                     "Experiences are now live in more cities, including college towns.", "2026-09-18",
                     "Business Operations and Growth"),
        ],
        "functions": {"Business Operations and Growth": "Strategy / growth", "Marketing": "Marketing",
                      "AirCover Claims": "Operations"},
        "contacts": {
            "Business Operations and Growth": FoundContact("Jordan Kim (mock)", "Head of Growth Strategy",
                                                           "jordan.kim@example.com", True, "US", "director"),
            "AirCover Claims": FoundContact("Priya Shah (mock)", "Claims Operations Manager",
                                            "priya.shah@example.com", False, "GB", "manager"),
        },
    },
    "spotify": {
        "candidate": CompanyCandidate("Spotify", "spotify.com", "Audio streaming (NYSE: SPOT)"),
        "public": True,
        "jobs": [
            Evidence("job_post", f"{M}/spotify/jobs/ops-support", "Operations Specialist, Platform",
                     "Support the operations of our subscription plans, including Student.",
                     "2026-11-03", "Operations and Business Support"),
            Evidence("job_post", f"{M}/spotify/jobs/finance", "Financial Analyst",
                     "Model subscriber revenue and plan mix across markets.",
                     "2026-10-08", "Finance / Accounting"),
        ],
        "filings": [
            Evidence("filing", f"{M}/spotify/20-f-2025", "Form 20-F (mock excerpt)",
                     "Retention of Student subscribers after graduation is a focus for the Premium business.",
                     "2026-02-04", "Operations and Business Support"),
            Evidence("filing", f"{M}/spotify/20-f-2025-mix", "Form 20-F, plan mix (mock excerpt)",
                     "Plan mix shifts affect average revenue per user.", "2026-02-04", "Finance / Accounting"),
        ],
        "press": [
            Evidence("blog", f"{M}/spotify/eng/student", "Engineering blog: Student plan verification (mock)",
                     "We rebuilt how Student plan eligibility is checked each year.", "2026-07-22",
                     "Operations and Business Support"),
        ],
        "functions": {"Operations and Business Support": "Operations", "Finance / Accounting": "Finance"},
        "contacts": {},
    },
}

AMBIGUOUS = {
    "delta": [
        CompanyCandidate("Delta Air Lines", "delta.com", "Airline"),
        CompanyCandidate("Delta Faucet", "deltafaucet.com", "Plumbing fixtures"),
        CompanyCandidate("Delta Dental", "deltadental.com", "Dental insurance"),
    ],
}

_GENERIC_TEAMS = [
    ("Growth Marketing", "Marketing", "Plan and measure campaigns to reach new customer segments."),
    ("Data and Analytics", "Data", "Build dashboards and analyze churn across customer cohorts."),
    ("Customer Operations", "Operations", "Improve support processes and response times."),
    ("Partnerships", "Business development", "Grow partnerships with universities and community groups."),
]


def _slug(name: str) -> str:
    return "".join(ch for ch in name.lower() if ch.isalnum()) or "company"


def generic(name: str) -> dict:
    """Deterministic fake research for a company with no fixture (the 'name only' path)."""
    slug = _slug(name)
    h = int(hashlib.sha256(slug.encode()).hexdigest(), 16)
    teams = [_GENERIC_TEAMS[(h + i) % len(_GENERIC_TEAMS)] for i in range(3)]
    jobs, press = [], []
    for i, (team, _fn, quote) in enumerate(teams):
        for j in range(2 if i < 2 else 1):  # third team gets one signal -> hidden as a weak idea
            jobs.append(Evidence("job_post", f"{M}/{slug}/jobs/{_slug(team)}-{j}", f"{team} role {j + 1}",
                                 quote, f"2026-1{j}-0{i + 1}", team))
    press.append(Evidence("press", f"{M}/{slug}/news/1", f"{name} newsroom (mock)",
                          f"{name} announced plans to expand this year.", "2026-09-01", teams[0][0]))
    return {
        "candidate": CompanyCandidate(name.strip(), f"{slug}.com", "Mock company (no fixture)"),
        "public": h % 2 == 0,
        "jobs": jobs,
        "filings": [],
        "press": press,
        "functions": {t: fn for t, fn, _ in teams},
        "contacts": {},
    }


def lookup(name_or_domain: str) -> dict:
    key = _slug(name_or_domain.split(".")[0])
    return DEMO.get(key) or generic(name_or_domain)
