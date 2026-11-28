"""Dashboard: today's numbers, alerts and shortcuts. Financial sections only for finance roles."""

from datetime import date, datetime

import plotly.express as px
import plotly.graph_objects as go
import streamlit as st

from database.connection import get_session
from database.models import OrderStatus
from services.customer_service import CustomerService
from services.inventory_service import InventoryService
from services.invoice_service import InvoiceService
from services.permissions import accessible_pages, has_permission
from services.reminder_service import ReminderService
from services.service_order_service import ServiceOrderService
from services.vehicle_service import VehicleService
from utils.ui import (
    PAGES,
    money,
    plural,
    require_page,
    show_unexpected_error,
    status_label,
)

user = require_page("dashboard")
role = user["role"]
sees_money = has_permission(role, "reports") or has_permission(role, "invoices")
sees_reminders = has_permission(role, "reminders")
sees_customers = has_permission(role, "customers") or has_permission(role, "view_customers")

CHART_COLORS = ["#d97757", "#7c9a6d", "#7a8fa3", "#c85a54", "#6b6757", "#b8a88a"]
CHART_LAYOUT = dict(
    paper_bgcolor="rgba(0,0,0,0)",
    plot_bgcolor="rgba(0,0,0,0)",
    font=dict(color="#3d3a2a"),
    margin=dict(t=40, b=10),
)

st.title("📊 Dashboard")
st.caption(f"Welcome, {user['full_name']} · {datetime.now():%d %b %Y, %H:%M}")

# Shortcuts to the pages this role can open.
shortcuts = [p for p in accessible_pages(role) if p != "dashboard"]
for col, page in zip(st.columns(len(shortcuts) or 1), shortcuts, strict=False):
    col.page_link(PAGES[page]["file"], label=PAGES[page]["title"], icon=PAGES[page]["icon"])

try:
    with get_session() as db:
        orders = ServiceOrderService(db)
        inventory = InventoryService(db)
        invoices = InvoiceService(db)
        low_stock = inventory.get_low_stock()

        reminders_due = ReminderService(db).due() if sees_reminders else []
        tasks_due = CustomerService(db).open_tasks(until=date.today()) if sees_customers else []
        estimates = orders.get_count(OrderStatus.ESTIMATE) if has_permission(role, "orders") else 0

        st.markdown("### Overview")
        cols = st.columns(6)
        cols[0].metric("👥 Customers", CustomerService(db).get_count())
        cols[1].metric("🚗 Vehicles", VehicleService(db).get_count())
        cols[2].metric("🔧 Active orders", orders.get_active_count())
        cols[3].metric("📦 Low-stock items", len(low_stock))
        if sees_money:
            cols[4].metric("💰 Open invoices", len(invoices.get_outstanding()))
        if sees_reminders:
            cols[5].metric("🔔 Services due", len(reminders_due))

        st.divider()
        left, right = st.columns(2)
        with left:
            st.markdown("#### Work orders by status (30 days)")
            breakdown = {
                k: v for k, v in orders.get_statistics(30)["status_breakdown"].items() if v
            }
            if breakdown:
                fig = px.pie(
                    values=list(breakdown.values()),
                    names=list(breakdown.keys()),
                    color_discrete_sequence=CHART_COLORS,
                )
                fig.update_traces(textposition="inside", textinfo="percent+label")
                fig.update_layout(**CHART_LAYOUT)
                st.plotly_chart(fig, use_container_width=True)
            else:
                st.info("No work orders in the last 30 days.")

        with right:
            if sees_money:
                st.markdown("#### Revenue (30 days)")
                stats = invoices.get_statistics(30)
                values = [stats["total_invoiced"], stats["total_paid"], stats["total_outstanding"]]
                fig = go.Figure(
                    go.Bar(
                        x=["Invoiced", "Collected", "Outstanding"],
                        y=[float(v) for v in values],
                        marker_color=["#d97757", "#7c9a6d", "#c85a54"],
                        text=[money(v) for v in values],
                        textposition="auto",
                    )
                )
                fig.update_layout(**CHART_LAYOUT)
                st.plotly_chart(fig, use_container_width=True)
            else:
                st.markdown("#### Recent work orders")
                for order in orders.get_all(limit=8):
                    st.markdown(f"- **{order.order_number}** · {status_label(order.status)}")

        st.divider()
        st.markdown("#### Alerts")
        if low_stock:
            st.warning(f"📦 **{plural(len(low_stock), 'part')}** at or below their reorder level")
            for part in low_stock[:5]:
                st.markdown(
                    f"- **{part.name}**: {part.stock_quantity} left (reorder at {part.reorder_level})"
                )
        else:
            st.success("✅ All stock levels are healthy")

        if tasks_due:
            st.warning(
                f"📌 **{plural(len(tasks_due), 'customer follow-up')}** due today or overdue (Customers → Follow-ups)"
            )
            for task in tasks_due[:5]:
                st.markdown(f"- {task.text} · {task.customer.name} · due {task.due_date:%d %b}")
        if estimates:
            st.info(f"📝 **{plural(estimates, 'estimate')}** waiting for the customer's answer")

        if reminders_due:
            overdue_services = sum(i.overdue for i in reminders_due)
            st.info(
                f"🔔 **{plural(len(reminders_due), 'vehicle')}** due for service"
                + (f" ({overdue_services} overdue)" if overdue_services else "")
                + ". Send reminders from the Reminders page."
            )

        if sees_money and (overdue := invoices.get_overdue()):
            st.error(f"💰 **{plural(len(overdue), 'invoice')}** overdue")
            for inv in overdue[:5]:
                st.markdown(
                    f"- **{inv.invoice_number}**: {money(inv.balance_due)} due since {inv.due_date}"
                )

        if sees_money:
            st.divider()
            st.markdown("#### Inventory value")
            value = inventory.get_inventory_value()
            cols = st.columns(4)
            cols[0].metric("Parts", value["total_parts"])
            cols[1].metric("Units", value["total_units"])
            cols[2].metric("At cost", money(value["cost_value"]))
            cols[3].metric("At retail", money(value["retail_value"]))
except Exception as exc:
    show_unexpected_error(exc)
