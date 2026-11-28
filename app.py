"""AutoSure entry point: `streamlit run app.py`.

This file is the router. Logged out, the only page is the login form. Logged in, the
sidebar lists only the pages the user's role may open (see services/permissions.py).
Each page also re-checks access itself via utils.ui.require_page.
"""

import logging
import time

import streamlit as st

import config
from database.audit import set_actor
from database.connection import get_session, test_connection
from services.auth_service import AuthService
from services.permissions import accessible_pages
from utils.ui import PAGES, apply_theme

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")

DEMO_LOGINS = """
| Role | Email | Password |
|---|---|---|
| Admin | admin@carservice.com | Admin@123 |
| Manager | manager@carservice.com | Manager@123 |
| Cashier | cashier@carservice.com | Cashier@123 |
| Technician | tech1@carservice.com … tech5@carservice.com | Tech@123 |
"""


def login_page() -> None:
    st.markdown("<h1 style='text-align:center'>🚗 AutoSure</h1>", unsafe_allow_html=True)
    st.markdown(
        f"<p style='text-align:center'>{config.app_config.COMPANY_NAME} · workshop management</p>",
        unsafe_allow_html=True,
    )
    ok, message = test_connection()
    if not ok:
        st.error(message)
        st.info(
            "Run `python -m database.init_db` to create the database (AUTOSURE_DB in .env sets its path)."
        )
        st.stop()

    _, middle, _ = st.columns([1, 2, 1])
    with middle:
        with st.form("login"):
            email = st.text_input("Email")
            password = st.text_input("Password", type="password")
            submitted = st.form_submit_button("Sign in", type="primary", use_container_width=True)
        if submitted:
            with get_session() as db:
                user, msg = AuthService(db).authenticate_user(email, password)
            if user:
                st.session_state.user = {
                    "id": user.id,
                    "username": user.username,
                    "email": user.email,
                    "full_name": user.full_name,
                    "role": user.role,
                    "technician_id": user.technician_id,
                }
                st.session_state.last_activity = time.time()
                st.rerun()
            st.error(msg)
        with st.expander("Demo logins"):
            st.markdown(DEMO_LOGINS)


apply_theme()
set_actor(None)  # never let a previous run's user leak into this one
user = st.session_state.get("user")
if user:
    pages = [
        st.Page(PAGES[name]["file"], title=PAGES[name]["title"], icon=PAGES[name]["icon"])
        for name in accessible_pages(user["role"])
    ]
else:
    pages = [st.Page(login_page, title="Log in", icon="🔑")]

st.navigation(pages).run()
