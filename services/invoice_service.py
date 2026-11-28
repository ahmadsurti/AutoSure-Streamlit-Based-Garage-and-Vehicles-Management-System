"""Invoices and payments."""

from datetime import date, timedelta
from decimal import Decimal

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

import config
from database.models import (
    ZERO,
    Invoice,
    InvoiceStatus,
    OrderStatus,
    Payment,
    ServiceOrder,
    money,
    utcnow,
)
from services.gst import compute_tax
from services.numbering import fy_stem, next_document_number

PAYMENT_METHODS = ["cash", "upi", "card", "bank_transfer", "cheque"]
OPEN_STATUSES = (InvoiceStatus.UNPAID, InvoiceStatus.PARTIAL)
_NUMBER_RETRIES = 3


class InvoiceService:
    def __init__(self, db: Session):
        self.db = db

    # ── Queries (never write) ────────────────────────────────────────────────

    def get_all(self, skip: int = 0, limit: int = 100, status: str | None = None):
        query = self.db.query(Invoice)
        if status:
            query = query.filter(Invoice.status == status)
        return query.order_by(Invoice.created_at.desc()).offset(skip).limit(limit).all()

    def get_by_id(self, invoice_id: int) -> Invoice | None:
        return self.db.get(Invoice, invoice_id)

    def get_by_number(self, invoice_number: str) -> Invoice | None:
        return (
            self.db.query(Invoice)
            .filter(Invoice.invoice_number == invoice_number.strip().upper())
            .first()
        )

    def get_by_customer(self, customer_id: int) -> list[Invoice]:
        return (
            self.db.query(Invoice)
            .filter(Invoice.customer_id == customer_id)
            .order_by(Invoice.created_at.desc())
            .all()
        )

    def get_overdue(self) -> list[Invoice]:
        return (
            self.db.query(Invoice)
            .filter(Invoice.status.in_(OPEN_STATUSES), Invoice.due_date < date.today())
            .order_by(Invoice.due_date)
            .all()
        )

    def get_outstanding(self) -> list[Invoice]:
        return (
            self.db.query(Invoice)
            .filter(Invoice.status.in_(OPEN_STATUSES))
            .order_by(Invoice.created_at)
            .all()
        )

    # ── Commands ─────────────────────────────────────────────────────────────

    def create_from_order(
        self,
        order_id: int,
        discount: Decimal | float = 0,
        due_days: int | None = None,
    ) -> tuple[Invoice | None, str]:
        """Bill a completed work order as a GST tax invoice. Moves the order to 'invoiced'.

        Each line is taxed at its own GST rate; the discount lowers the taxable value.
        """
        order = self.db.get(ServiceOrder, order_id)
        if not order:
            return None, "Work order not found"
        if order.status != OrderStatus.COMPLETED:
            return None, "Work order must be completed before invoicing"
        if order.invoice and order.invoice.status != InvoiceStatus.CANCELLED:
            return None, "This order already has an invoice"

        order.calculate_totals()
        discount_amount = money(discount)
        if discount_amount < ZERO:
            return None, "Discount cannot be negative"
        if discount_amount > money(order.total_amount):
            return None, "Discount cannot be larger than the subtotal"
        gstin = order.customer.gstin if order.customer else None
        tax = compute_tax(order, gstin, discount_amount)
        days = config.app_config.PAYMENT_TERMS_DAYS if due_days is None else due_days

        for _ in range(_NUMBER_RETRIES):
            invoice = Invoice(
                invoice_number=next_document_number(
                    self.db, Invoice.invoice_number, fy_stem(config.app_config.INVOICE_PREFIX)
                ),
                service_order=order,
                customer_id=order.customer_id,
                subtotal=tax.subtotal,
                discount_amount=tax.discount,
                cgst_amount=tax.cgst,
                sgst_amount=tax.sgst,
                igst_amount=tax.igst,
                tax_amount=tax.total_tax,
                place_of_supply=tax.place_of_supply,
                customer_gstin=gstin,
                total_amount=tax.total,
                status=InvoiceStatus.UNPAID,
                due_date=date.today() + timedelta(days=days),
            )
            invoice.update_status()  # a 100% discount is paid immediately
            order.status = OrderStatus.INVOICED
            self.db.add(invoice)
            try:
                self.db.commit()
                return invoice, f"Invoice {invoice.invoice_number} created"
            except IntegrityError:  # number taken a moment ago; try the next one
                self.db.rollback()
        return None, "Could not allocate an invoice number. Please try again."

    def add_payment(
        self,
        invoice_id: int,
        amount: Decimal | float,
        payment_method: str,
        reference: str | None = None,
        notes: str | None = None,
        received_by: int | None = None,
    ) -> tuple[Payment | None, str]:
        invoice = self.get_by_id(invoice_id)
        if not invoice:
            return None, "Invoice not found"
        if invoice.status == InvoiceStatus.CANCELLED:
            return None, "Cannot add a payment to a cancelled invoice"
        amount = money(amount)
        if amount <= ZERO:
            return None, "Payment amount must be positive"
        if payment_method not in PAYMENT_METHODS:
            return None, f"Unknown payment method '{payment_method}'"

        payment = Payment(
            amount=amount,
            payment_method=payment_method,
            reference=(reference or "").strip() or None,
            notes=(notes or "").strip() or None,
            paid_at=utcnow(),
            received_by=received_by,
        )
        invoice.payments.append(payment)
        invoice.update_status()
        self.db.commit()
        symbol = config.app_config.CURRENCY_SYMBOL
        return payment, f"Payment of {symbol}{amount:,.2f} recorded"

    def cancel_invoice(self, invoice_id: int, reason: str | None = None) -> tuple[bool, str]:
        """Cancel an unpaid invoice and reopen its order for billing."""
        invoice = self.get_by_id(invoice_id)
        if not invoice:
            return False, "Invoice not found"
        if invoice.status == InvoiceStatus.CANCELLED:
            return False, "Invoice is already cancelled"
        if invoice.payments:
            return False, "Cannot cancel an invoice that has payments"

        invoice.status = InvoiceStatus.CANCELLED
        invoice.notes = f"CANCELLED: {(reason or '').strip() or 'No reason given'}"
        if invoice.service_order:
            invoice.service_order.status = OrderStatus.COMPLETED
        self.db.commit()
        return True, "Invoice cancelled; the work order can be billed again"

    # ── Stats ────────────────────────────────────────────────────────────────

    def get_statistics(self, days: int = 30) -> dict:
        since = utcnow() - timedelta(days=days)
        invoices = (
            self.db.query(Invoice)
            .filter(Invoice.created_at >= since, Invoice.status != InvoiceStatus.CANCELLED)
            .all()
        )
        total_invoiced = sum((money(i.total_amount) for i in invoices), ZERO)
        total_paid = sum((min(i.amount_paid, money(i.total_amount)) for i in invoices), ZERO)
        return {
            "total_invoices": len(invoices),
            "total_invoiced": total_invoiced,
            "total_paid": total_paid,
            "total_outstanding": total_invoiced - total_paid,
            "status_breakdown": {
                s.value: sum(i.status == s for i in invoices)
                for s in (InvoiceStatus.PAID, InvoiceStatus.PARTIAL, InvoiceStatus.UNPAID)
            },
            "collection_rate": float(total_paid / total_invoiced * 100) if total_invoiced else 0.0,
            "period_days": days,
        }

    def get_payments_since(self, days: int) -> list[Payment]:
        since = utcnow() - timedelta(days=days)
        return (
            self.db.query(Payment).filter(Payment.paid_at >= since).order_by(Payment.paid_at).all()
        )

    def get_count(self, status: str | None = None) -> int:
        query = self.db.query(Invoice)
        if status:
            query = query.filter(Invoice.status == status)
        return query.count()
