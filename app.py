"""Lumnus outreach agent: Streamlit entry point.

    streamlit run app.py
"""

from __future__ import annotations

import streamlit as st

from outreach.config import get_config
from ui import (add_company_page, admin_page, company_page, compare_page, draft_page, queue_page,
                tracker_page)
from ui.theme import ASSETS, inject_css

st.set_page_config(page_title="Lumnus outreach", page_icon=str(ASSETS / "mark.svg"), layout="wide")
inject_css()
st.logo(str(ASSETS / "logo.svg"), size="large", icon_image=str(ASSETS / "mark.svg"))

pages = {
    "queue": st.Page(queue_page.render, title="My queue", icon=":material/inbox:", url_path="queue", default=True),
    "add": st.Page(add_company_page.render, title="Add company", icon=":material/add_business:", url_path="add"),
    "company": st.Page(company_page.render, title="Company", icon=":material/apartment:", url_path="company"),
    "compare": st.Page(compare_page.render, title="Compare teams", icon=":material/compare:", url_path="compare"),
    "draft": st.Page(draft_page.render, title="Draft review", icon=":material/edit_note:", url_path="draft"),
    "tracker": st.Page(tracker_page.render, title="Tracker", icon=":material/view_kanban:", url_path="tracker"),
    "admin": st.Page(admin_page.render, title="Admin", icon=":material/settings:", url_path="admin"),
}
st.session_state["_pages"] = pages

nav = st.navigation({"Work": [pages["queue"], pages["add"], pages["company"], pages["compare"], pages["draft"]],
                     "Manage": [pages["tracker"], pages["admin"]]})
if get_config().provider_mode == "mock":
    st.session_state["_mock_mode"] = True
nav.run()
