"""Reports: revenue, collections trend, work orders, customers and stock for a chosen period."""

from datetime import date, timedelta
from io import BytesIO

import pandas as pd
import plotly.express as px
import streamlit as st
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table

import config
from database.connection import get_session
from database.models import CustomerType
from services.customer_service import CustomerService
from services.inventory_service import InventoryService
from services.invoice_service import InvoiceService
from services.service_order_service import ServiceOrderService
from utils.ui import CUSTOMER_TYPE_LABELS, money, require_page, show_unexpected_error

require_page("reports")

PERIODS = {"Last 7 days": 7, "Last 30 days": 30, "Last 90 days": 90, "Last 12 months": 365}
COLORS = ["#d97757", "#7c9a6d", "#7a8fa3", "#c85a54", "#6b6757", "#b8a88a"]


def summary_pdf(days: int, revenue: dict, orders: dict, customers: dict, stock: dict) -> bytes:
    """One-page PDF of the headline numbers (ReportLab fonts lack ₹, so amounts use Rs.)."""
    rs = lambda v: f"Rs. {float(v):,.2f}"  # noqa: E731
    styles = getSampleStyleSheet()
    rows = [
        ["Invoiced", rs(revenue["total_invoiced"])],
        ["Collected", rs(revenue["total_paid"])],
        ["Outstanding", rs(revenue["total_outstanding"])],
        ["Collection rate", f"{revenue['collection_rate']:.1f}%"],
        ["Work orders", str(orders["total_orders"])],
        ["Average billed order", rs(orders["average_order_value"])],
        ["New customers", str(customers["new"])],
        ["Stock value (retail)", rs(stock["retail_value"])],
        ["Low-stock parts", str(stock["low"])],
    ]
    buffer = BytesIO()
    SimpleDocTemplate(buffer, pagesize=A4).build(
        [
            Paragraph(f"{config.app_config.COMPANY_NAME}: business report", styles["Title"]),
            Paragraph(f"{date.today() - timedelta(days=days)} to {date.today()}", styles["Normal"]),
            Spacer(1, 20),
            Table(rows, colWidths=[200, 200]),
        ]
    )
    return buffer.getvalue()


st.title("📈 Reports")
period = st.selectbox("Period", list(PERIODS), index=1, key="report_period")
days = PERIODS[period]

try:
    with get_session() as db:
        invoices = InvoiceService(db)
        revenue = invoices.get_statistics(days)
        orders = ServiceOrderService(db).get_statistics(days)
        customer_svc = CustomerService(db)
        inventory = InventoryService(db)

        st.subheader("💰 Revenue")
        cols = st.columns(4)
        cols[0].metric("Invoiced", money(revenue["total_invoiced"]))
        cols[1].metric("Collected", money(revenue["total_paid"]))
        cols[2].metric("Outstanding", money(revenue["total_outstanding"]))
        cols[3].metric("Collection rate", f"{revenue['collection_rate']:.1f}%")

        payments = invoices.get_payments_since(days)
        if payments:
            daily = (
                pd.DataFrame(
                    {"Date": p.paid_at.date(), "Collected": float(p.amount)} for p in payments
                )
                .groupby("Date", as_index=False)
                .sum()
            )
            st.plotly_chart(
                px.bar(daily, x="Date", y="Collected", color_discrete_sequence=COLORS),
                use_container_width=True,
            )
        else:
            st.info("No payments in this period.")

        st.divider()
        st.subheader("🔧 Work orders")
        left, right = st.columns(2)
        left.metric("Work orders", orders["total_orders"])
        left.metric("Average billed order", money(orders["average_order_value"]))
        left.metric("Billed work (before tax)", money(orders["total_revenue"]))
        breakdown = {k: v for k, v in orders["status_breakdown"].items() if v}
        if breakdown:
            fig = px.pie(
                values=list(breakdown.values()),
                names=list(breakdown),
                color_discrete_sequence=COLORS,
            )
            right.plotly_chart(fig, use_container_width=True)

        st.divider()
        st.subheader("👥 Customers")
        types = {CUSTOMER_TYPE_LABELS[t]: len(customer_svc.get_by_type(t)) for t in CustomerType}
        new_customers = customer_svc.count_new_since(days)
        cols = st.columns(len(types) + 2)
        cols[0].metric("Total", customer_svc.get_count())
        cols[1].metric(f"New ({period.lower()})", new_customers)
        for col, (label, count) in zip(cols[2:], types.items(), strict=True):
            col.metric(label, count)

        st.divider()
        st.subheader("📦 Stock")
        value = inventory.get_inventory_value()
        low = inventory.get_low_stock()
        cols = st.columns(4)
        cols[0].metric("Retail value", money(value["retail_value"]))
        cols[1].metric("Cost value", money(value["cost_value"]))
        cols[2].metric("Low stock", len(low))
        cols[3].metric("Out of stock", len(inventory.get_out_of_stock()))

        st.divider()
        st.download_button(
            "📄 Download PDF summary",
            summary_pdf(
                days,
                revenue,
                orders,
                {"new": new_customers},
                {"retail_value": value["retail_value"], "low": len(low)},
            ),  # fmt: skip
            file_name=f"autosure_report_{date.today():%Y%m%d}.pdf",
            mime="application/pdf",
        )
except Exception as exc:
    show_unexpected_error(exc)
