"""Users (admin only): create logins, change roles, deactivate, reset passwords."""

import pandas as pd
import streamlit as st

from database.connection import get_session
from database.models import Role
from services.user_service import UserService
from utils.ui import require_page, show_result, show_unexpected_error

user = require_page("users")
ROLES = list(Role)


def manage_user(svc: UserService, account) -> None:
    st.subheader(f"{account.full_name} · @{account.username}")
    st.caption(
        f"{account.email} · last login: {account.last_login:%d %b %Y %H:%M}"
        if account.last_login
        else f"{account.email} · never logged in"
    )
    left, right = st.columns(2)
    with left, st.form(f"edit_{account.id}"):
        st.markdown("**Role & status**")
        name = st.text_input("Full name", value=account.full_name)
        role = st.selectbox("Role", ROLES, index=ROLES.index(account.role), format_func=str.title)
        active = st.toggle("Active (can log in)", value=bool(account.is_active))
        if st.form_submit_button("Save", type="primary"):
            updated, msg = svc.update(
                account.id, actor_id=user["id"], role=role, is_active=active, full_name=name
            )
            if show_result(updated, msg):
                st.rerun()
    with right, st.form(f"reset_{account.id}", clear_on_submit=True):
        st.markdown("**Reset password**")
        new_password = st.text_input(
            "New password",
            type="password",
            help="At least 8 characters, with a letter and a number",
        )
        if st.form_submit_button("Reset password"):
            ok, msg = svc.reset_password(account.id, new_password)
            show_result(ok, msg)


def new_user_form(svc: UserService) -> None:
    role = st.selectbox("Role *", ROLES, format_func=str.title, key="new_role")
    technicians = svc.unlinked_technicians() if role == Role.TECHNICIAN else []
    with st.form("new_user", clear_on_submit=True):
        left, right = st.columns(2)
        full_name = left.text_input("Full name *")
        username = left.text_input("Username *", placeholder="e.g. rkumar")
        email = right.text_input("Email *")
        password = right.text_input(
            "Temporary password *",
            type="password",
            help="At least 8 characters, with a letter and a number",
        )
        technician = None
        if role == Role.TECHNICIAN:
            technician = st.selectbox(
                "Technician record",
                [None, *technicians],
                format_func=lambda t: (
                    "Create a new technician record"
                    if t is None
                    else f"{t.name} ({t.employee_id or 'no ID'})"
                ),
            )
        if st.form_submit_button("Create user", type="primary"):
            created, msg = svc.create(
                username, email, full_name, role, password,
                technician_id=technician.id if technician else None,
            )  # fmt: skip
            show_result(created, msg)


st.title("🔐 Users")
try:
    with get_session() as db:
        svc = UserService(db)
        list_tab, add_tab = st.tabs(["👥 Users", "➕ New user"])
        with list_tab:
            accounts = svc.get_all()
            table = pd.DataFrame(
                {
                    "Name": a.full_name,
                    "Username": a.username,
                    "Email": a.email,
                    "Role": a.role.title(),
                    "Status": "✅ Active" if a.is_active else "⛔ Inactive",
                    "Last login": f"{a.last_login:%d %b %Y %H:%M}" if a.last_login else "never",
                }
                for a in accounts
            )
            st.caption("Click a row to change the role, deactivate or reset the password.")
            picked = st.dataframe(
                table, hide_index=True, use_container_width=True,
                on_select="rerun", selection_mode="single-row",
            )  # fmt: skip
            if picked.selection.rows:
                st.divider()
                manage_user(svc, accounts[picked.selection.rows[0]])
        with add_tab:
            new_user_form(svc)
except Exception as exc:
    show_unexpected_error(exc)
