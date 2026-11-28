"""Customers: list, search, add, edit, delete. Cashiers get a read-only view."""

import pandas as pd
import streamlit as st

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
    status_label,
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
                "notes": notes,
            }
    return None


def show_customer(svc: CustomerService, customer) -> None:
    st.subheader(customer.name)
    history = svc.get_service_history(customer.id)
    cols = st.columns(4)
    cols[0].metric("Type", CUSTOMER_TYPE_LABELS.get(customer.customer_type, customer.customer_type))
    cols[1].metric("Work orders", history["total_orders"])
    cols[2].metric("Billed", money(history["total_spent"]))
    cols[3].metric("Balance due", money(history["balance"]))

    left, right = st.columns(2)
    left.markdown(f"**Phone:** {customer.phone or '-'}  \n**Email:** {customer.email or '-'}")
    right.markdown(f"**Address:** {customer.address or '-'}  \n**Notes:** {customer.notes or '-'}")

    if customer.vehicles:
        st.markdown("**Vehicles:** " + ", ".join(
            f"{v.display_name} ({v.license_plate or 'no plate'})" for v in customer.vehicles
        ))  # fmt: skip
    if history["orders"]:
        st.markdown("**Recent work orders**")
        for order in history["orders"][:5]:
            st.markdown(
                f"- {order.order_number} · {status_label(order.status)} · {money(order.total_amount)}"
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


st.title("👥 Customers")
try:
    with get_session() as db:
        svc = CustomerService(db)
        tabs = st.tabs(["📋 Customers", "➕ Add customer"] if can_edit else ["📋 Customers"])

        with tabs[0]:
            search_col, type_col = st.columns([3, 1])
            query = search_col.text_input(
                "Search by name, phone or email", placeholder="Type to search…"
            )
            type_filter = type_col.selectbox(
                "Type",
                [None, *TYPES],
                format_func=lambda t: "All" if t is None else CUSTOMER_TYPE_LABELS[t],
            )
            if query:
                customers = svc.search(query)
            elif type_filter:
                customers = svc.get_by_type(type_filter)
            else:
                customers = svc.get_all(limit=500)
            if type_filter:
                customers = [c for c in customers if c.customer_type == type_filter]

            if not customers:
                st.info("No customers found.")
            else:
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
                st.caption("Click a row to see details.")
                picked = st.dataframe(
                    table, hide_index=True, use_container_width=True,
                    on_select="rerun", selection_mode="single-row",
                )  # fmt: skip
                if picked.selection.rows:
                    st.divider()
                    show_customer(svc, customers[picked.selection.rows[0]])

        if can_edit:
            with tabs[1]:
                if (data := customer_form("new_customer")) is not None:
                    created, msg = svc.create(**data)
                    show_result(created, msg)
except Exception as exc:
    show_unexpected_error(exc)
