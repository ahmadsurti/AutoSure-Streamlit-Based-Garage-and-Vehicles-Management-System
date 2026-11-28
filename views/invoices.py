"""Invoices: list, record payments, cancel, download PDF."""

from datetime import date

import pandas as pd
import streamlit as st

from database.connection import get_session
from database.models import InvoiceStatus
from services.invoice_pdf import build_invoice_pdf
from services.invoice_service import OPEN_STATUSES, PAYMENT_METHODS, InvoiceService
from utils.ui import money, require_page, show_result, show_unexpected_error

user = require_page("invoices")

STATUS_ICONS = {"paid": "✅", "partial": "💵", "unpaid": "💰", "cancelled": "❌"}


def invoice_panel(svc: InvoiceService, invoice) -> None:
    st.subheader(
        f"{invoice.invoice_number} · {STATUS_ICONS.get(invoice.status, '')} {invoice.status}"
    )
    left, right = st.columns(2)
    order = invoice.service_order
    left.markdown(
        f"**Customer:** {invoice.customer.name if invoice.customer else '-'}  \n"
        f"**Work order:** {order.order_number if order else '-'}  \n"
        + (f"**Customer GSTIN:** {invoice.customer_gstin}  \n" if invoice.customer_gstin else "")
        + f"**Issued:** {invoice.created_at:%d %b %Y} · **Due:** {invoice.due_date or '-'}"
    )
    right.markdown(
        f"Subtotal {money(invoice.subtotal)}  \n"
        f"Discount −{money(invoice.discount_amount)} · "
        + (
            f"IGST {money(invoice.igst_amount)}"
            if invoice.igst_amount
            else f"CGST {money(invoice.cgst_amount)} + SGST {money(invoice.sgst_amount)}"
        )
        + "  \n"
        f"**Total {money(invoice.total_amount)} · Paid {money(invoice.amount_paid)} · "
        f"Balance {money(invoice.balance_due)}**"
    )
    if invoice.overpaid_amount:
        st.info(f"Overpaid by {money(invoice.overpaid_amount)}.")
    if invoice.notes:
        st.caption(invoice.notes)

    if invoice.payments:
        st.markdown("**Payments**")
        for p in invoice.payments:
            ref = f" · {p.reference}" if p.reference else ""
            st.markdown(
                f"- {money(p.amount)} by {p.payment_method.replace('_', ' ')} on {p.paid_at:%d %b %Y %H:%M}{ref}"
            )

    st.download_button(
        "⬇️ Download PDF", build_invoice_pdf(invoice),
        file_name=f"{invoice.invoice_number}.pdf", mime="application/pdf",
    )  # fmt: skip

    if invoice.status in OPEN_STATUSES:
        with st.form(f"pay_{invoice.id}", clear_on_submit=True):
            st.markdown("**Record a payment**")
            c1, c2, c3 = st.columns([1, 1, 2])
            amount = c1.number_input("Amount (₹)", min_value=0.0, value=float(invoice.balance_due))
            method = c2.selectbox(
                "Method", PAYMENT_METHODS, format_func=lambda m: m.replace("_", " ").title()
            )
            reference = c3.text_input("Reference", placeholder="UPI ref, cheque no…")
            if st.form_submit_button("Record payment", type="primary"):
                payment, msg = svc.add_payment(
                    invoice.id, amount, method, reference, received_by=user["id"]
                )
                if show_result(payment, msg):
                    st.rerun()

    if invoice.status != InvoiceStatus.CANCELLED and not invoice.payments:
        with st.expander("Cancel invoice"):
            reason = st.text_input("Reason", key=f"reason_{invoice.id}")
            if st.button("Cancel this invoice", key=f"cancel_{invoice.id}"):
                ok, msg = svc.cancel_invoice(invoice.id, reason)
                if show_result(ok, msg):
                    st.rerun()


st.title("🧾 Invoices")
try:
    with get_session() as db:
        svc = InvoiceService(db)
        stats = svc.get_statistics(30)
        cols = st.columns(4)
        cols[0].metric("Invoices (30 days)", stats["total_invoices"])
        cols[1].metric("Invoiced", money(stats["total_invoiced"]))
        cols[2].metric("Collected", money(stats["total_paid"]))
        cols[3].metric("Outstanding", money(stats["total_outstanding"]))
        st.divider()

        c1, c2, c3 = st.columns([2, 1, 1])
        query = c1.text_input("Search by invoice number or customer")
        status = c2.selectbox("Status", ["All", *InvoiceStatus])
        overdue_only = c3.toggle("Overdue only")

        invoices = svc.get_overdue() if overdue_only else svc.get_all(limit=500)
        if status != "All":
            invoices = [i for i in invoices if i.status == status]
        if query:
            q = query.strip().lower()
            invoices = [
                i for i in invoices
                if q in i.invoice_number.lower() or (i.customer and q in i.customer.name.lower())
            ]  # fmt: skip

        if not invoices:
            st.info("No invoices found.")
        else:
            table = pd.DataFrame(
                {
                    "Invoice": i.invoice_number,
                    "Status": f"{STATUS_ICONS.get(i.status, '')} {i.status}",
                    "Customer": i.customer.name if i.customer else "-",
                    "Total": money(i.total_amount),
                    "Balance": money(i.balance_due),
                    "Due": i.due_date,
                    "Days overdue": max((date.today() - i.due_date).days, 0)
                    if i.due_date and i.status in OPEN_STATUSES
                    else 0,
                }
                for i in invoices
            )
            st.caption("Click a row to record a payment, download the PDF or cancel.")
            picked = st.dataframe(
                table, hide_index=True, use_container_width=True,
                on_select="rerun", selection_mode="single-row",
            )  # fmt: skip
            if picked.selection.rows:
                st.divider()
                invoice_panel(svc, invoices[picked.selection.rows[0]])
except Exception as exc:
    show_unexpected_error(exc)
