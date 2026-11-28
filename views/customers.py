"""Customers and the CRM around them: 360° view, timeline, notes, follow-ups, at-risk list.

Cashiers can't edit customer details, but can log notes and follow-ups (front desk work).
"""

from datetime import date, timedelta

import pandas as pd
import streamlit as st

import config
from database.connection import get_session
from database.models import CustomerType
from services.customer_service import CustomerService
from services.permissions import has_permission
from utils.ui import (
    CUSTOMER_TYPE_HELP,
    CUSTOMER_TYPE_LABELS,
    money,
    require_page,
    show_result,
    show_unexpected_error,
)

user = require_page("customers")
can_edit = has_permission(user["role"], "customers")
can_delete = has_permission(user["role"], "delete")  # admin only

TYPES = list(CustomerType)


def customer_form(key: str, customer=None) -> dict | None:
    """Render a customer form. Returns the entered fields when submitted."""
    with st.form(key, clear_on_submit=customer is None):
        left, right = st.columns(2)
        name = left.text_input("Name *", value=customer.name if customer else "")
        phone = left.text_input("Phone", value=(customer.phone or "") if customer else "")
        ctype = left.selectbox(
            "Customer type",
            TYPES,
            index=TYPES.index(customer.customer_type) if customer else 0,
            format_func=CUSTOMER_TYPE_LABELS.get,
            help=CUSTOMER_TYPE_HELP,
        )
        gstin = left.text_input(
            "GSTIN", value=(customer.gstin or "") if customer else "", max_chars=15,
            help="Business customers only: printed on their GST invoices",
        )  # fmt: skip
        email = right.text_input("Email", value=(customer.email or "") if customer else "")
        address = right.text_area("Address", value=(customer.address or "") if customer else "")
        notes = st.text_area("Notes", value=(customer.notes or "") if customer else "")
        if st.form_submit_button("Save" if customer else "Add customer", type="primary"):
            return {
                "name": name,
                "phone": phone,
                "email": email,
                "address": address,
                "customer_type": ctype,
                "gstin": gstin,
                "notes": notes,
            }
    return None


def show_customer(svc: CustomerService, customer) -> None:
    """The 360° view: numbers, contact, timeline, and quick notes/follow-ups."""
    st.subheader(customer.name)
    history = svc.get_service_history(customer.id)
    cols = st.columns(5)
    cols[0].metric("Type", CUSTOMER_TYPE_LABELS.get(customer.customer_type, customer.customer_type))
    cols[1].metric("Visits", history["total_orders"])
    cols[2].metric("Lifetime billed", money(history["total_spent"]))
    cols[3].metric("Balance due", money(history["balance"]))
    cols[4].metric(
        "Last visit", f"{history['last_visit']:%d %b %Y}" if history["last_visit"] else "-"
    )

    left, right = st.columns(2)
    left.markdown(
        f"**Phone:** {customer.phone or '-'}  \n**Email:** {customer.email or '-'}"
        + (f"  \n**GSTIN:** {customer.gstin}" if customer.gstin else "")
    )
    right.markdown(f"**Address:** {customer.address or '-'}  \n**Notes:** {customer.notes or '-'}")
    if customer.vehicles:
        st.markdown("**Vehicles:** " + ", ".join(
            f"{v.display_name} ({v.license_plate or 'no plate'})" for v in customer.vehicles
        ))  # fmt: skip

    note_col, task_col = st.columns(2)
    with note_col, st.form(f"note_{customer.id}", clear_on_submit=True):
        text = st.text_input("Add a note", placeholder="Prefers Saturday mornings…")
        if st.form_submit_button("Save note"):
            note, msg = svc.add_note(customer.id, text, user["id"])
            if show_result(note, msg):
                st.rerun()
    with task_col, st.form(f"task_{customer.id}", clear_on_submit=True):
        c1, c2 = st.columns([3, 2])
        text = c1.text_input("Add a follow-up", placeholder="Call about the AC quote")
        due = c2.date_input("Due", value=date.today() + timedelta(days=1))
        if st.form_submit_button("Add follow-up"):
            task, msg = svc.add_task(customer.id, text, due, user["id"])
            if show_result(task, msg):
                st.rerun()

    open_tasks = [a for a in customer.activities if a.kind == "task" and not a.done_at]
    for task in open_tasks:
        c1, c2 = st.columns([5, 1])
        c1.markdown(f"📌 **{task.text}** · due {task.due_date:%d %b %Y}")
        if c2.button("Done", key=f"done_{task.id}"):
            ok, msg = svc.complete_task(task.id)
            if show_result(ok, msg):
                st.rerun()

    with st.expander("🕓 Timeline", expanded=True):
        events = svc.timeline(customer)
        if not events:
            st.caption("Nothing yet.")
        for event in events[:50]:
            st.markdown(
                f"{event.icon} **{event.title}** · {event.at:%d %b %Y}"
                + (f"  \n{event.detail}" if event.detail else "")
            )

    if can_edit:
        with st.expander("✏️ Edit customer"):
            if (data := customer_form(f"edit_{customer.id}", customer)) is not None:
                updated, msg = svc.update(customer.id, **data)
                if show_result(updated, msg):
                    st.rerun()
    if can_delete and st.button("🗑️ Delete customer", key=f"delete_{customer.id}"):
        ok, msg = svc.delete(customer.id)
        if show_result(ok, msg):
            st.rerun()


def customer_list(svc: CustomerService) -> None:
    search_col, type_col = st.columns([3, 1])
    query = search_col.text_input("Search by name, phone or email", placeholder="Type to search…")
    type_filter = type_col.selectbox(
        "Type",
        [None, *TYPES],
        format_func=lambda t: "All" if t is None else CUSTOMER_TYPE_LABELS[t],
    )
    customers = svc.search(query) if query else svc.get_all(limit=500)
    if type_filter:
        customers = [c for c in customers if c.customer_type == type_filter]
    if not customers:
        st.info("No customers found.")
        return
    table = pd.DataFrame(
        {
            "Name": c.name,
            "Phone": c.phone or "-",
            "Email": c.email or "-",
            "Type": CUSTOMER_TYPE_LABELS.get(c.customer_type, c.customer_type),
            "Vehicles": len(c.vehicles),
        }
        for c in customers
    )
    st.caption("Click a row for the full customer view.")
    picked = st.dataframe(
        table,
        hide_index=True,
        use_container_width=True,
        on_select="rerun",
        selection_mode="single-row",
    )
    if picked.selection.rows:
        st.divider()
        show_customer(svc, customers[picked.selection.rows[0]])


def follow_ups(svc: CustomerService) -> None:
    tasks = svc.open_tasks()
    if not tasks:
        st.success("✅ No open follow-ups.")
        return
    today = date.today()
    for task in tasks:
        overdue = task.due_date < today
        c1, c2 = st.columns([5, 1])
        c1.markdown(
            f"{'🔴' if overdue else '📌'} **{task.text}** · {task.customer.name} "
            f"({task.customer.phone or 'no phone'}) · due {task.due_date:%d %b %Y}"
        )
        if c2.button("Done", key=f"fu_done_{task.id}"):
            ok, msg = svc.complete_task(task.id)
            if show_result(ok, msg):
                st.rerun()


def at_risk(svc: CustomerService) -> None:
    days = config.app_config.AT_RISK_DAYS
    st.caption(
        f"Customers who haven't visited in over {days} days. A friendly call or offer can win them back."
    )
    rows = svc.at_risk()
    if not rows:
        st.success("✅ Every customer has visited recently.")
        return
    st.dataframe(
        pd.DataFrame(
            {
                "Customer": c.name,
                "Phone": c.phone or "-",
                "Last visit": f"{seen:%d %b %Y}",
                "Days away": (date.today() - seen.date()).days,
                "Lifetime billed": money(svc.get_service_history(c.id)["total_spent"]),
            }
            for c, seen in rows
        ),
        hide_index=True,
        use_container_width=True,
    )


st.title("👥 Customers")
try:
    with get_session() as db:
        svc = CustomerService(db)
        names = ["📋 Customers", "📌 Follow-ups", "⚠️ At risk"] + (
            ["➕ Add customer"] if can_edit else []
        )
        tabs = st.tabs(names)
        with tabs[0]:
            customer_list(svc)
        with tabs[1]:
            follow_ups(svc)
        with tabs[2]:
            at_risk(svc)
        if can_edit:
            with tabs[3]:
                if (data := customer_form("new_customer")) is not None:
                    created, msg = svc.create(**data)
                    show_result(created, msg)
except Exception as exc:
    show_unexpected_error(exc)
