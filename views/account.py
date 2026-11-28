"""My account: profile and password change. Available to every logged-in user."""

import streamlit as st

from database.connection import get_session
from services.user_service import UserService
from utils.ui import require_page, show_result, show_unexpected_error

user = require_page("account")

st.title("👤 My Account")
st.markdown(f"**{user['full_name']}** · {user['role'].title()} · {user['email']}")

try:
    with get_session() as db, st.form("change_password", clear_on_submit=True):
        st.markdown("**Change password**")
        current = st.text_input("Current password", type="password")
        new = st.text_input(
            "New password",
            type="password",
            help="At least 8 characters, with a letter and a number",
        )
        confirm = st.text_input("Repeat new password", type="password")
        if st.form_submit_button("Change password", type="primary"):
            if new != confirm:
                st.error("The new passwords don't match")
            else:
                ok, msg = UserService(db).change_own_password(user["id"], current, new)
                show_result(ok, msg)
except Exception as exc:
    show_unexpected_error(exc)
