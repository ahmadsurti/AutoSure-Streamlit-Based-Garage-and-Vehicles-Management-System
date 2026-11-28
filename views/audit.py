"""Audit log (admin only): who changed what, and when."""

import pandas as pd
import streamlit as st

from database.connection import get_session
from services.audit_service import AuditService, describe_changes
from services.user_service import UserService
from utils.ui import require_page, show_unexpected_error

require_page("audit")

PERIODS = {"Today": 1, "Last 7 days": 7, "Last 30 days": 30, "Last 12 months": 365}
ACTIONS = ["create", "update", "delete", "login", "login_failed"]

st.title("📜 Audit Log")
st.caption(
    "Every change to customers, vehicles, orders, stock, invoices, payments and users is recorded automatically."
)
try:
    with get_session() as db:
        audit = AuditService(db)
        people = UserService(db).get_all()

        c1, c2, c3, c4 = st.columns(4)
        period = c1.selectbox("Period", list(PERIODS), index=1)
        entity = c2.selectbox(
            "Record type",
            [None, *audit.entities()],
            format_func=lambda e: "All" if e is None else e.replace("_", " "),
        )
        action = c3.selectbox(
            "Action",
            [None, *ACTIONS],
            format_func=lambda a: "All" if a is None else a.replace("_", " "),
        )
        person = c4.selectbox(
            "User", [None, *people], format_func=lambda u: "Everyone" if u is None else u.full_name
        )
        text = st.text_input(
            "Search", placeholder="An order number, SKU, name, or a value that changed"
        )

        entries = audit.search(
            days=PERIODS[period], entity=entity, action=action,
            user_id=person.id if person else None, text=text,
        )  # fmt: skip
        if not entries:
            st.info("Nothing recorded for these filters.")
        else:
            st.dataframe(
                pd.DataFrame(
                    {
                        "When": f"{e.at:%d %b %Y %H:%M:%S}",
                        "Who": e.user.full_name if e.user else "system",
                        "Action": e.action.replace("_", " "),
                        "Record": f"{e.entity.replace('_', ' ')} · {e.label or ''}",
                        "Changes": describe_changes(e),
                    }
                    for e in entries
                ),
                hide_index=True,
                use_container_width=True,
            )
            st.caption(f"{len(entries)} entries (UTC times, newest first, max 500).")
except Exception as exc:
    show_unexpected_error(exc)
