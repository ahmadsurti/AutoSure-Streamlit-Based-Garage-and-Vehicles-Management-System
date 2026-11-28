"""Work orders and estimates: create, move through the workflow, add parts, bill, job board.

Every action goes through ServiceOrderService / InvoiceService with the logged-in user,
so the rules (allowed statuses, stock, technician restrictions) live in one place.
"""

from datetime import date

import pandas as pd
import streamlit as st

from database.connection import get_session
from database.models import OrderStatus, ServiceType
from services.audit_service import AuditService, describe_changes
from services.customer_service import CustomerService
from services.gst import compute_tax
from services.inventory_service import InventoryService
from services.invoice_service import InvoiceService
from services.permissions import has_permission
from services.reminder_service import ReminderService
from services.service_order_service import (
    ACTIVE_STATUSES,
    ALLOWED_TRANSITIONS,
    EDITABLE_STATUSES,
    QUOTE_STATUSES,
    ServiceOrderService,
)
from services.technician_service import TechnicianService
from services.vehicle_service import VehicleService
from utils.ui import (
    money,
    require_page,
    show_result,
    show_unexpected_error,
    status_label,
)

user = require_page("service_orders")
role = user["role"]
can_manage = has_permission(role, "orders")  # create, assign, delete
can_bill = has_permission(role, "invoices")
is_technician = has_permission(role, "update_own_orders") and not can_manage


def can_update(order) -> bool:
    return can_manage or (is_technician and order.technician_id == user.get("technician_id"))


def order_panel(db, order) -> None:
    orders = ServiceOrderService(db)
    kind = "Estimate" if order.status in QUOTE_STATUSES else "Work order"
    st.subheader(f"{kind} {order.order_number} · {status_label(order.status)}")

    left, right = st.columns(2)
    left.markdown(
        f"**Customer:** {order.customer.name if order.customer else '-'}  \n"
        f"**Vehicle:** {order.vehicle.display_name if order.vehicle else '-'} "
        f"({order.vehicle.license_plate if order.vehicle and order.vehicle.license_plate else 'no plate'})  \n"
        f"**Technician:** {order.technician.name if order.technician else 'Unassigned'}  \n"
        f"**Due:** {order.estimated_completion or '-'}"
    )
    right.markdown(
        f"**Complaint:** {order.complaint or '-'}  \n"
        f"**Diagnosis:** {order.diagnosis or '-'}  \n"
        f"**Notes:** {order.notes or '-'}"
    )

    lines = [
        {
            "Item": i.description,
            "Type": "Labour",
            "Qty": float(i.labor_hours or 0),
            "Amount": money(i.labor_cost),
        }
        for i in order.service_items
    ] + [
        {
            "Item": f"{p.part.sku} · {p.part.name}",
            "Type": "Part",
            "Qty": p.quantity,
            "Amount": money(p.total_price),
        }
        for p in order.order_parts
    ]
    if lines:
        st.dataframe(pd.DataFrame(lines), hide_index=True, use_container_width=True)
    cols = st.columns(3)
    cols[0].metric("Labour", money(order.labor_total))
    cols[1].metric("Parts", money(order.parts_total))
    cols[2].metric("Total (before tax)", money(order.total_amount))

    if order.status == OrderStatus.ESTIMATE:
        estimate_actions(db, orders, order)

    with st.expander("🕓 History"):
        for entry in AuditService(db).history("service_orders", order.id):
            who = entry.user.full_name if entry.user else "system"
            detail = describe_changes(entry)
            st.markdown(
                f"- {entry.at:%d %b %H:%M} · **{who}** · {entry.action}"
                + (f": {detail}" if detail else "")
            )

    if can_update(order):
        next_statuses = orders.allowed_next_statuses(order)
        if is_technician:
            next_statuses = [s for s in next_statuses if s != OrderStatus.CANCELLED]
        with st.form(f"status_{order.id}"):
            st.markdown(
                "**Update work order**" if kind == "Work order" else "**Approve or decline**"
            )
            new_status = st.selectbox(
                "Move to", [order.status, *next_statuses], format_func=status_label,
                help="Only the steps allowed from the current status are listed",
            )  # fmt: skip
            diagnosis = st.text_area("Diagnosis", value=order.diagnosis or "")
            if st.form_submit_button("Save", type="primary"):
                updated, msg = orders.update_status(order.id, new_status, diagnosis, actor=user)
                if show_result(updated, msg):
                    st.rerun()

        if order.status in EDITABLE_STATUSES:
            parts_section(db, orders, order)

    if can_bill and order.status == OrderStatus.COMPLETED:
        billing_section(db, order)

    deletable = can_manage and order.status in (
        OrderStatus.PENDING,
        OrderStatus.CANCELLED,
        *QUOTE_STATUSES,
    )
    if deletable and st.button(f"🗑️ Delete {kind.lower()}", key=f"delete_{order.id}"):
        ok, msg = orders.delete(order.id)
        if show_result(ok, msg):
            st.rerun()


def estimate_actions(db, orders: ServiceOrderService, order) -> None:
    """Share the estimate with the customer. Approving = moving it to 'pending' below."""
    text = orders.estimate_text(order)
    with st.expander("💬 Send estimate to the customer", expanded=True):
        message = st.text_area("Message", value=text, height=200, key=f"est_{order.id}")
        link = ReminderService(db).whatsapp_link(order.vehicle, message) if order.vehicle else None
        if link:
            st.link_button("Open WhatsApp", link)
        else:
            st.caption("No mobile number on file; copy the message instead.")
        st.caption(
            "When the customer says yes, move the estimate to **pending**: parts are taken from stock then."
        )


def parts_section(db, orders: ServiceOrderService, order) -> None:
    st.markdown("**Parts**")
    for line in order.order_parts:
        c1, c2 = st.columns([5, 1])
        c1.write(f"{line.quantity} × {line.part.name} @ {money(line.unit_price)}")
        if c2.button("Remove", key=f"rm_{line.id}"):
            ok, msg = orders.remove_part(line.id, actor=user)
            if show_result(ok, msg):
                st.rerun()

    parts = InventoryService(db).get_all(limit=1000)
    if order.status != OrderStatus.ESTIMATE:  # estimates may quote parts that are out of stock
        parts = [p for p in parts if p.stock_quantity > 0]
    if not parts:
        st.caption("No parts in stock.")
        return
    with st.form(f"add_part_{order.id}", clear_on_submit=True):
        c1, c2, c3 = st.columns([4, 1, 1])
        part = c1.selectbox(
            "Add part", parts,
            format_func=lambda p: f"{p.sku} · {p.name} · {money(p.selling_price)} ({p.stock_quantity} in stock)",
        )  # fmt: skip
        qty = c2.number_input("Qty", min_value=1, value=1)
        if c3.form_submit_button("Add"):
            line, msg = orders.add_part(order.id, part.id, int(qty), actor=user)
            if show_result(line, msg):
                st.rerun()


def billing_section(db, order) -> None:
    st.markdown("**Create GST invoice**")
    discount = st.number_input("Discount (₹)", min_value=0.0, value=0.0, key=f"disc_{order.id}")
    gstin = order.customer.gstin if order.customer else None
    if discount <= float(order.total_amount or 0):
        tax = compute_tax(order, gstin, discount)
        split = (
            f"IGST {money(tax.igst)} (out of state)"
            if tax.interstate
            else f"CGST {money(tax.cgst)} + SGST {money(tax.sgst)}"
        )
        st.markdown(
            f"Taxable {money(tax.taxable)} · {split} · **Total {money(tax.total)}**"
            + (f"  \nBill to GSTIN {gstin}" if gstin else "")
        )
    if st.button("Create invoice", type="primary", key=f"invoice_{order.id}"):
        invoice, msg = InvoiceService(db).create_from_order(order.id, discount=discount)
        if show_result(invoice, msg):
            st.rerun()


def job_board(db, orders: ServiceOrderService) -> None:
    """Kanban view of open jobs, with a one-click move to the usual next step."""
    rows = orders.get_all(limit=500)
    if is_technician:
        rows = [o for o in rows if o.technician_id == user.get("technician_id")]
    columns = [*ACTIVE_STATUSES, OrderStatus.COMPLETED]
    next_step = {
        OrderStatus.PENDING: OrderStatus.IN_PROGRESS,
        OrderStatus.IN_PROGRESS: OrderStatus.COMPLETED,
        OrderStatus.WAITING_PARTS: OrderStatus.IN_PROGRESS,
    }
    for col, status in zip(st.columns(len(columns)), columns, strict=True):
        jobs = [o for o in rows if o.status == status]
        col.markdown(f"**{status_label(status)}** ({len(jobs)})")
        for order in jobs:
            with col.container(border=True):
                st.markdown(
                    f"**{order.order_number[-4:]}** · {order.vehicle.display_name if order.vehicle else '-'}  \n"
                    f"{order.customer.name if order.customer else '-'}  \n"
                    f"👷 {order.technician.name if order.technician else 'Unassigned'}"
                )
                target = next_step.get(status)
                movable = target and target in ALLOWED_TRANSITIONS[status] and can_update(order)
                if movable and st.button(f"→ {target.replace('_', ' ')}", key=f"board_{order.id}"):
                    updated, msg = orders.update_status(order.id, target, actor=user)
                    if show_result(updated, msg):
                        st.rerun()


def new_order_form(db) -> None:
    customers = CustomerService(db).get_all(limit=1000)
    if not customers:
        st.warning("Add a customer first.")
        return
    customer = st.selectbox(
        "Customer *", customers, format_func=lambda c: f"{c.name} · {c.phone or ''}"
    )
    vehicles = VehicleService(db).get_by_customer(customer.id)
    if not vehicles:
        st.warning("This customer has no vehicles. Register one on the Vehicles page first.")
        return
    services = (
        db.query(ServiceType)
        .filter(ServiceType.is_active.is_(True))
        .order_by(ServiceType.name)
        .all()
    )
    technicians = TechnicianService(db).get_active()

    with st.form("new_order", clear_on_submit=True):
        left, right = st.columns(2)
        vehicle = left.selectbox(
            "Vehicle *",
            vehicles,
            format_func=lambda v: f"{v.display_name} ({v.license_plate or 'no plate'})",
        )
        technician = left.selectbox(
            "Technician",
            [None, *technicians],
            format_func=lambda t: "Unassigned" if t is None else t.name,
        )
        due = left.date_input("Estimated completion", value=date.today())
        odometer = left.number_input(
            "Odometer reading (km)",
            min_value=0,
            value=None,
            placeholder="from the dashboard",
            help="Used to plan the next service by kilometres",
        )
        chosen = right.multiselect(
            "Services", services, format_func=lambda s: f"{s.name} · {money(s.base_price)}"
        )
        complaint = right.text_area(
            "Customer complaint", placeholder="Brakes squeal when stopping…"
        )
        notes = st.text_area("Internal notes")
        as_estimate = st.toggle(
            "Save as an estimate (quote) first",
            help="Nothing is taken from stock until the customer approves",
        )
        if st.form_submit_button("Create", type="primary"):
            order, msg = ServiceOrderService(db).create(
                customer_id=customer.id,
                vehicle_id=vehicle.id,
                service_type_ids=[s.id for s in chosen],
                complaint=complaint,
                technician_id=technician.id if technician else None,
                estimated_completion=due,
                notes=notes,
                odometer_km=int(odometer) if odometer is not None else None,
                estimate=as_estimate,
            )
            show_result(order, msg)


st.title("🔧 Work Orders")
try:
    with get_session() as db:
        orders = ServiceOrderService(db)
        names = ["📋 Work orders", "🗂️ Job board"] + (["➕ New work order"] if can_manage else [])
        tabs = st.tabs(names)

        with tabs[0]:
            c1, c2, c3 = st.columns([2, 1, 1])
            query = c1.text_input(
                "Search by order number or customer", placeholder="WO-2026… or a name"
            )
            status = c2.selectbox(
                "Status", [None, *orders.STATUS_FLOW],
                format_func=lambda s: "All" if s is None else status_label(s),
            )  # fmt: skip
            mine_only = is_technician and c3.toggle("Only my orders", value=True)

            if mine_only:
                rows = orders.get_by_technician(user.get("technician_id") or -1)
            else:
                rows = orders.get_all(limit=500)
            if status:
                rows = [o for o in rows if o.status == status]
            if query:
                q = query.strip().lower()
                rows = [
                    o for o in rows
                    if q in o.order_number.lower() or (o.customer and q in o.customer.name.lower())
                ]  # fmt: skip

            if not rows:
                st.info("No work orders found.")
            else:
                table = pd.DataFrame(
                    {
                        "Order": o.order_number,
                        "Status": status_label(o.status),
                        "Customer": o.customer.name if o.customer else "-",
                        "Vehicle": o.vehicle.display_name if o.vehicle else "-",
                        "Technician": o.technician.name if o.technician else "Unassigned",
                        "Total": money(o.total_amount),
                        "Created": f"{o.created_at:%d %b %Y}",
                    }
                    for o in rows
                )
                st.caption("Click a row to open the work order.")
                picked = st.dataframe(
                    table, hide_index=True, use_container_width=True,
                    on_select="rerun", selection_mode="single-row",
                )  # fmt: skip
                if picked.selection.rows:
                    st.divider()
                    order_panel(db, rows[picked.selection.rows[0]])

        with tabs[1]:
            job_board(db, orders)
        if can_manage:
            with tabs[2]:
                new_order_form(db)
except Exception as exc:
    show_unexpected_error(exc)
