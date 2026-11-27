"""Visual layer: one stylesheet plus small HTML helpers (pills, headers, stat tiles, avatars).

Pages call these instead of raw st.markdown formatting so every screen shares one look.
Widgets that need styling sit in keyed containers: any container whose key starts with "card"
is drawn as a white card (see the CSS below).
"""

from __future__ import annotations

import html
import json
from pathlib import Path

import streamlit as st

ASSETS = Path(__file__).resolve().parent / "assets"

# Tone -> (background, text) for pills.
TONES = {
    "gray": ("#EEF1F6", "#4A5572"),
    "blue": ("#E7EDFF", "#2F4BC2"),
    "amber": ("#FFF3DC", "#94590B"),
    "green": ("#E3F6EC", "#17784A"),
    "violet": ("#F0EAFF", "#6237C8"),
    "red": ("#FDE8E8", "#B42323"),
    "teal": ("#E0F5F5", "#0F6E6E"),
}

STATE_TONE = {
    "Ready": "teal", "Claimed": "blue", "Awaiting approval": "amber", "Second approval": "amber",
    "Changes requested": "amber", "Approved": "green", "Gmail draft": "green", "Sent": "violet",
    "Replied": "green", "No reply": "gray", "Opted out": "red", "Blocked": "red", "Paused": "gray",
    "Rejected": "gray", "Researching": "blue", "Weak idea": "gray", "Superseded": "gray",
}

_AVATAR_COLORS = ["#3B5BDB", "#0F8A8A", "#7A4CE0", "#C2410C", "#15803D", "#BE185D", "#0E7490", "#4D5B7C"]

CSS = """
<style>
:root {
  --ink: #1B2337; --muted: #667089; --faint: #8A93A8; --line: #E3E7EF; --card: #FFFFFF;
  --brand: #3B5BDB; --brand-soft: #E7EDFF; --bg: #F5F7FB;
}
/* Page frame */
[data-testid="stMainBlockContainer"] { padding-top: 2.2rem; padding-bottom: 4rem; max-width: 1320px; }
[data-testid="stHeader"] { background: transparent; }
h1, h2, h3, h4 { letter-spacing: -0.015em; color: var(--ink); }
[data-testid="stMarkdownContainer"] p { line-height: 1.55; }
hr { margin: 1.2rem 0 !important; border-color: var(--line) !important; }

/* Sidebar */
[data-testid="stSidebar"] { border-right: 1px solid #1E2A55; }
[data-testid="stSidebarNav"] a { border-radius: 8px; margin: 1px 0; }
[data-testid="stSidebarNav"] a span { font-size: 0.92rem; }
[data-testid="stSidebarNav"] a[aria-current="page"] { background: #24336B !important; }
[data-testid="stSidebarNav"] a[aria-current="page"] span { color: #FFFFFF !important; font-weight: 600; }
[data-testid="stSidebarHeader"] { padding-top: 1.4rem; padding-bottom: 0.6rem; }
[data-testid="stSidebarHeader"] img { height: 40px !important; max-width: 200px; }

/* Cards: any st.container(key="card...") plus bordered containers */
[class*="st-key-card"], [data-testid="stVerticalBlockBorderWrapper"] {
  background: var(--card); border: 1px solid var(--line) !important; border-radius: 14px !important;
  box-shadow: 0 1px 2px rgba(16, 24, 40, 0.04), 0 1px 3px rgba(16, 24, 40, 0.03);
}
[class*="st-key-card"] { padding: 1.1rem 1.25rem 1.15rem 1.25rem; }
[class*="st-key-cardhover"]:hover { border-color: #C9D3F5 !important; box-shadow: 0 4px 14px rgba(40, 62, 140, 0.08); }
[class*="st-key-cardflat"] { box-shadow: none; background: #FBFCFE; }

/* Buttons */
.stButton button, .stFormSubmitButton button, .stDownloadButton button {
  font-weight: 600; font-size: 0.88rem; padding: 0.35rem 0.95rem; min-height: 2.35rem;
}
.stButton button p, .stFormSubmitButton button p { font-size: 0.88rem; font-weight: 600; }
.stButton button[kind="secondary"] { background: #FFFFFF; }
[data-testid="stCheckbox"] label p, .stToggle label p { font-size: 0.88rem; }
.stButton button[kind="tertiary"] { color: var(--brand); padding-left: 0; padding-right: 0; }

/* Inputs */
[data-testid="stTextInput"] label p, [data-testid="stTextArea"] label p, [data-testid="stSelectbox"] label p,
[data-testid="stMultiSelect"] label p, [data-testid="stNumberInput"] label p, [data-testid="stRadio"] > label p {
  font-size: 0.8rem; font-weight: 600; color: var(--muted); text-transform: none;
}
[data-testid="stMain"] [data-baseweb="input"], [data-testid="stMain"] [data-baseweb="textarea"],
[data-testid="stMain"] [data-baseweb="select"] > div { background: #FFFFFF !important; }
[data-testid="stMain"] [data-baseweb="input"] input, [data-testid="stMain"] textarea { background: #FFFFFF !important; }
textarea { font-size: 0.95rem !important; line-height: 1.6 !important; }

/* Tabs */
[data-baseweb="tab-list"] { gap: 0.25rem; border-bottom: 1px solid var(--line); }
[data-baseweb="tab"] { padding: 0.5rem 0.9rem !important; }
[data-baseweb="tab"] p { font-weight: 600; font-size: 0.9rem; }

/* Expanders */
[data-testid="stExpander"] details { border-radius: 12px; background: #FFFFFF; border-color: var(--line); }
[data-testid="stExpander"] summary p { font-weight: 600; font-size: 0.9rem; }

/* Alerts */
[data-testid="stAlert"] { border-radius: 12px; }

/* Custom HTML blocks */
.lx-eyebrow { font-size: 0.75rem; font-weight: 600; letter-spacing: 0.08em; text-transform: uppercase;
  color: var(--brand); margin-bottom: 0.25rem; }
.lx-title { font-size: 1.85rem; font-weight: 700; color: var(--ink); letter-spacing: -0.02em; line-height: 1.2;
  margin: 0; display: flex; align-items: center; gap: 0.75rem; }
.lx-sub { color: var(--muted); font-size: 0.95rem; margin-top: 0.35rem; }
.lx-meta { display: flex; flex-wrap: wrap; gap: 0.4rem 0.5rem; align-items: center; margin-top: 0.65rem; }
.lx-section { display: flex; align-items: baseline; justify-content: space-between; margin: 0.4rem 0 0.6rem 0; }
.lx-section h3 { font-size: 1.02rem; font-weight: 700; margin: 0; padding: 0; color: var(--ink); }
.lx-section span { font-size: 0.82rem; color: var(--faint); }

.lx-pill { display: inline-flex; align-items: center; gap: 0.35rem; border-radius: 999px; padding: 0.14rem 0.6rem;
  font-size: 0.76rem; font-weight: 600; line-height: 1.5; white-space: nowrap; }
.lx-pill .dot { width: 6px; height: 6px; border-radius: 50%; background: currentColor; opacity: 0.85; }
.lx-chip { display: inline-flex; align-items: center; gap: 0.3rem; border: 1px solid var(--line); background: #FFFFFF;
  border-radius: 999px; padding: 0.12rem 0.6rem; font-size: 0.78rem; color: var(--muted); white-space: nowrap; }
.lx-chip b { color: var(--ink); font-weight: 600; }

.lx-avatar { display: inline-flex; align-items: center; justify-content: center; border-radius: 10px; color: #FFFFFF;
  font-weight: 700; flex-shrink: 0; }
.lx-avatar.round { border-radius: 50%; }

.lx-kpis { display: grid; grid-template-columns: repeat(auto-fit, minmax(170px, 1fr)); gap: 0.85rem; margin: 0.4rem 0 1.2rem 0; }
.lx-kpi { background: #FFFFFF; border: 1px solid var(--line); border-radius: 14px; padding: 0.9rem 1.05rem;
  box-shadow: 0 1px 2px rgba(16, 24, 40, 0.04); }
.lx-kpi .k { font-size: 0.78rem; color: var(--muted); font-weight: 600; }
.lx-kpi .v { font-size: 1.7rem; font-weight: 700; color: var(--ink); line-height: 1.25; margin-top: 0.15rem; }
.lx-kpi .h { font-size: 0.76rem; color: var(--faint); margin-top: 0.1rem; }
.lx-kpi.accent { border-left: 4px solid var(--brand); }

.lx-row { display: flex; align-items: center; gap: 0.85rem; min-width: 0; }
.lx-row .t { font-weight: 600; color: var(--ink); font-size: 0.97rem; }
.lx-row .s { color: var(--muted); font-size: 0.86rem; margin-top: 0.08rem; }
.lx-row .grow { flex: 1; min-width: 0; }

.lx-cardtitle { font-size: 1.08rem; font-weight: 700; color: var(--ink); margin: 0; line-height: 1.3; }
.lx-muted { color: var(--muted); font-size: 0.86rem; }
.lx-faint { color: var(--faint); font-size: 0.8rem; }
.lx-project { background: #F7F9FD; border: 1px solid #E8ECF5; border-radius: 10px; padding: 0.7rem 0.85rem;
  margin-top: 0.75rem; }
.lx-project .lbl { font-size: 0.7rem; font-weight: 700; letter-spacing: 0.07em; text-transform: uppercase; color: var(--faint); }
.lx-project .pt { font-weight: 600; color: var(--ink); margin-top: 0.1rem; }
.lx-project .ps { color: var(--muted); font-size: 0.88rem; margin-top: 0.15rem; line-height: 1.5; }

.lx-score { display: flex; flex-direction: column; align-items: center; justify-content: center; width: 58px; height: 58px;
  border-radius: 14px; font-weight: 700; flex-shrink: 0; }
.lx-score .n { font-size: 1.35rem; line-height: 1; }
.lx-score .o { font-size: 0.62rem; font-weight: 600; opacity: 0.75; margin-top: 0.15rem; }

.lx-bar { height: 7px; background: #EDF0F6; border-radius: 99px; overflow: hidden; margin: 0.3rem 0 0.2rem 0; }
.lx-bar > div { height: 100%; border-radius: 99px; background: var(--brand); }

.lx-callout { border-radius: 12px; padding: 0.75rem 0.95rem; font-size: 0.9rem; line-height: 1.5;
  border: 1px solid; display: flex; gap: 0.6rem; align-items: flex-start; }
.lx-callout .ic { font-weight: 700; }

.lx-check { display: flex; gap: 0.55rem; align-items: flex-start; padding: 0.4rem 0; font-size: 0.89rem; color: var(--ink);
  border-bottom: 1px dashed #EEF0F5; }
.lx-check:last-child { border-bottom: none; }
.lx-check .ic { width: 20px; height: 20px; border-radius: 50%; display: inline-flex; align-items: center;
  justify-content: center; font-size: 0.72rem; font-weight: 700; flex-shrink: 0; margin-top: 0.05rem; }

.lx-claim { border-left: 3px solid; padding: 0.1rem 0 0.1rem 0.75rem; }
.lx-claim q { color: var(--ink); font-size: 0.92rem; line-height: 1.5; }
.lx-claim .src { font-size: 0.8rem; color: var(--muted); margin-top: 0.3rem; }
.lx-claim .src a { color: var(--brand); text-decoration: none; }

.lx-evidence { padding: 0.75rem 0; border-bottom: 1px solid #EEF0F5; }
.lx-evidence:last-child { border-bottom: none; }
.lx-evidence a { color: var(--ink); font-weight: 600; text-decoration: none; font-size: 0.92rem; }
.lx-evidence a:hover { color: var(--brand); }
.lx-evidence .q { color: var(--muted); font-size: 0.86rem; margin-top: 0.3rem; padding-left: 0.65rem;
  border-left: 2px solid #E3E7EF; line-height: 1.5; }

.lx-timeline { position: relative; padding-left: 1.2rem; }
.lx-timeline:before { content: ""; position: absolute; left: 5px; top: 6px; bottom: 6px; width: 2px; background: #E6E9F2; }
.lx-tl { position: relative; padding: 0 0 0.9rem 0; }
.lx-tl:before { content: ""; position: absolute; left: -1.2rem; top: 0.35rem; width: 12px; height: 12px; border-radius: 50%;
  background: #FFFFFF; border: 3px solid var(--brand); box-sizing: border-box; }
.lx-tl .e { font-weight: 600; font-size: 0.9rem; color: var(--ink); text-transform: capitalize; }
.lx-tl .w { color: var(--muted); font-size: 0.82rem; }

.lx-colhead { display: flex; align-items: center; justify-content: space-between; padding: 0.15rem 0.1rem 0.5rem 0.1rem;
  font-weight: 700; font-size: 0.85rem; color: var(--ink); }
.lx-colhead .c { background: #E6EAF3; color: var(--muted); border-radius: 99px; padding: 0 0.5rem; font-size: 0.75rem; }

.lx-empty { text-align: center; padding: 2.2rem 1rem; color: var(--muted); border: 1px dashed #D5DBE8;
  border-radius: 14px; background: #FBFCFE; }
.lx-empty .t { font-weight: 600; color: var(--ink); margin-bottom: 0.2rem; }

.lx-steps { counter-reset: s; margin: 0.3rem 0 0 0; padding: 0; list-style: none; }
.lx-steps li { counter-increment: s; display: flex; gap: 0.7rem; padding: 0.45rem 0; font-size: 0.88rem; color: var(--muted); }
.lx-steps li:before { content: counter(s); width: 22px; height: 22px; border-radius: 50%; background: var(--brand-soft);
  color: var(--brand); font-weight: 700; font-size: 0.75rem; display: inline-flex; align-items: center;
  justify-content: center; flex-shrink: 0; }
.lx-steps li b { color: var(--ink); }

.lx-brand { display: flex; align-items: center; gap: 0.65rem; padding: 0.2rem 0 0.9rem 0; }
.lx-brand .mark { width: 34px; height: 34px; border-radius: 9px; background: linear-gradient(135deg, #5B7BFF, #3B5BDB);
  color: #FFFFFF; display: flex; align-items: center; justify-content: center; font-weight: 800; font-size: 1.05rem; }
.lx-brand .n { color: #FFFFFF; font-weight: 700; font-size: 1rem; line-height: 1.15; }
.lx-brand .s { color: #8C98BD; font-size: 0.75rem; }
.lx-mock { background: rgba(255, 176, 32, 0.12); color: #F5C76A; border: 1px solid rgba(255, 176, 32, 0.3);
  border-radius: 10px; padding: 0.5rem 0.7rem; font-size: 0.78rem; line-height: 1.4; }
.lx-side-label { color: #8C98BD; font-size: 0.72rem; font-weight: 600; letter-spacing: 0.08em; text-transform: uppercase;
  margin: 0.4rem 0 0.2rem 0; }
</style>
"""


def esc(text: object) -> str:
    return html.escape("" if text is None else str(text))


def inject_css() -> None:
    st.markdown(CSS, unsafe_allow_html=True)


def html_block(markup: str) -> None:
    """Render an HTML fragment. Newlines are stripped so Markdown never turns it into a code block."""
    st.markdown(" ".join(line.strip() for line in markup.splitlines()), unsafe_allow_html=True)


def pill(label: str, tone: str = "gray", dot: bool = True) -> str:
    bg, fg = TONES.get(tone, TONES["gray"])
    d = '<span class="dot"></span>' if dot else ""
    return f'<span class="lx-pill" style="background:{bg};color:{fg}">{d}{esc(label)}</span>'


def status_pill(label: str) -> str:
    return pill(label, STATE_TONE.get(label, "gray"))


def chip(label: str, value: object | None = None) -> str:
    inner = f"{esc(label)} <b>{esc(value)}</b>" if value is not None else esc(label)
    return f'<span class="lx-chip">{inner}</span>'


def avatar(name: str | None, size: int = 36, round_: bool = False) -> str:
    name = (name or "?").strip() or "?"
    words = [w for w in name.split("(")[0].split() if w[:1].isalnum()]
    initials = (words[0][0] + (words[1][0] if len(words) > 1 else "")).upper() if words else "?"
    color = _AVATAR_COLORS[sum(map(ord, name)) % len(_AVATAR_COLORS)]
    cls = "lx-avatar round" if round_ else "lx-avatar"
    return (f'<span class="{cls}" style="width:{size}px;height:{size}px;background:{color};'
            f'font-size:{max(11, size * 0.4):.0f}px">{esc(initials)}</span>')


def page_header(title: str, subtitle: str | None = None, *, eyebrow: str | None = None, meta: list[str] | None = None,
                icon_name: str | None = None) -> None:
    av = avatar(icon_name, 44) if icon_name else ""
    parts = [f'<div class="lx-eyebrow">{esc(eyebrow)}</div>' if eyebrow else "",
             f'<div class="lx-title">{av}<span>{esc(title)}</span></div>',
             f'<div class="lx-sub">{esc(subtitle)}</div>' if subtitle else "",
             f'<div class="lx-meta">{"".join(meta)}</div>' if meta else ""]
    html_block(f'<div style="margin-bottom:0.4rem">{"".join(parts)}</div>')


def section(title: str, note: str | None = None) -> None:
    html_block(f'<div class="lx-section"><h3>{esc(title)}</h3>{f"<span>{esc(note)}</span>" if note else ""}</div>')


def kpis(items: list[tuple[str, object, str | None]], accent_first: bool = False) -> None:
    tiles = []
    for i, (label, value, hint) in enumerate(items):
        cls = "lx-kpi accent" if accent_first and i == 0 else "lx-kpi"
        tiles.append(f'<div class="{cls}"><div class="k">{esc(label)}</div><div class="v">{esc(value)}</div>'
                     + (f'<div class="h">{esc(hint)}</div>' if hint else "") + "</div>")
    html_block(f'<div class="lx-kpis">{"".join(tiles)}</div>')


def score_tile(score: float | None, out_of: int = 100) -> str:
    if score is None:
        bg, fg, n = TONES["gray"][0], TONES["gray"][1], "-"
    else:
        tone = "green" if score >= 80 else "blue" if score >= 60 else "amber" if score >= 40 else "gray"
        bg, fg = TONES[tone]
        n = f"{score:.0f}"
    return f'<div class="lx-score" style="background:{bg};color:{fg}"><span class="n">{n}</span><span class="o">/ {out_of}</span></div>'


def bar(value: float, maximum: float, color: str = "#3B5BDB") -> str:
    pct = 0 if not maximum else max(0.0, min(100.0, 100.0 * float(value) / float(maximum)))
    return f'<div class="lx-bar"><div style="width:{pct:.0f}%;background:{color}"></div></div>'


def callout(text: str, tone: str = "blue", icon: str = "i") -> None:
    bg, fg = TONES.get(tone, TONES["blue"])
    html_block(f'<div class="lx-callout" style="background:{bg};color:{fg};border-color:{fg}22">'
               f'<span class="ic">{esc(icon)}</span><span>{text}</span></div>')


def empty(title: str, text: str = "") -> None:
    html_block(f'<div class="lx-empty"><div class="t">{esc(title)}</div><div>{esc(text)}</div></div>')


def project_block(title: str | None, summary: str | None, label: str = "Proposed project") -> str:
    if not title:
        return ""
    return (f'<div class="lx-project"><div class="lbl">{esc(label)}</div><div class="pt">{esc(title)}</div>'
            + (f'<div class="ps">{esc(summary)}</div>' if summary else "") + "</div>")


def check_item(text: str, tone: str) -> str:
    bg, fg = TONES[tone]
    icon = {"green": "&#10003;", "amber": "!", "red": "&#10005;", "violet": "2"}.get(tone, "&#8226;")
    return f'<div class="lx-check"><span class="ic" style="background:{bg};color:{fg}">{icon}</span><span>{esc(text)}</span></div>'


def fmt_time(ts: str | None) -> str:
    return (ts or "")[:16].replace("T", " ")


def to_json(obj: object) -> str:
    return json.dumps(obj)
