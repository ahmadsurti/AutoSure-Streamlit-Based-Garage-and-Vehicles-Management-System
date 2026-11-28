"""Invoicing and payments."""

from decimal import Decimal

import pytest

from database.models import InvoiceStatus as I
from database.models import OrderStatus as S
from services.invoice_service import InvoiceService
from services.service_order_service import ServiceOrderService


@pytest.fixture
def invoices(db):
    return InvoiceService(db)


@pytest.fixture
def completed_order(db, shop):
    orders = ServiceOrderService(db)
    order, _ = orders.create(shop.customer.id, shop.vehicle.id, [shop.oil.id])  # ₹1200
    orders.update_status(order.id, S.IN_PROGRESS)
    orders.update_status(order.id, S.COMPLETED)
    return order


def test_invoice_totals_with_gst(invoices, completed_order):
    inv, _ = invoices.create_from_order(completed_order.id, tax_rate=Decimal("0.18"))
    assert inv.subtotal == Decimal("1200.00")
    assert inv.tax_amount == Decimal("216.00")
    assert inv.total_amount == Decimal("1416.00")
    assert inv.status == I.UNPAID
    assert completed_order.status == S.INVOICED


def test_uses_configured_tax_rate_by_default(invoices, completed_order):
    inv, _ = invoices.create_from_order(completed_order.id)
    assert inv.tax_rate == Decimal("0.18")


def test_only_completed_orders_can_be_invoiced(db, invoices, shop):
    order, _ = ServiceOrderService(db).create(shop.customer.id, shop.vehicle.id)
    inv, msg = invoices.create_from_order(order.id)
    assert inv is None and "completed" in msg


def test_no_double_invoicing(invoices, completed_order):
    invoices.create_from_order(completed_order.id)
    inv, msg = invoices.create_from_order(completed_order.id)
    assert inv is None


@pytest.mark.parametrize("discount", [-1, 5000])
def test_discount_bounds(invoices, completed_order, discount):
    inv, msg = invoices.create_from_order(completed_order.id, discount=discount)
    assert inv is None and "Discount" in msg  # used to allow negative invoice totals


def test_partial_then_full_payment(invoices, completed_order):
    inv, _ = invoices.create_from_order(completed_order.id, tax_rate=0)
    invoices.add_payment(inv.id, 500, "cash")
    assert inv.status == I.PARTIAL and inv.balance_due == Decimal("700.00")
    invoices.add_payment(inv.id, Decimal("700"), "upi")
    assert inv.status == I.PAID and inv.balance_due == 0


def test_overpayment_is_tracked(invoices, completed_order):
    inv, _ = invoices.create_from_order(completed_order.id, tax_rate=0)
    invoices.add_payment(inv.id, 1300, "cash")
    assert inv.status == I.PAID and inv.overpaid_amount == Decimal("100.00")


@pytest.mark.parametrize(("amount", "method"), [(0, "cash"), (-10, "cash"), (10, "bitcoin")])
def test_payment_validation(invoices, completed_order, amount, method):
    inv, _ = invoices.create_from_order(completed_order.id)
    payment, _ = invoices.add_payment(inv.id, amount, method)
    assert payment is None


def test_cancel_reopens_order_for_billing(invoices, completed_order):
    inv, _ = invoices.create_from_order(completed_order.id)
    ok, _ = invoices.cancel_invoice(inv.id, "wrong discount")
    assert ok and inv.status == I.CANCELLED and completed_order.status == S.COMPLETED
    again, _ = invoices.create_from_order(completed_order.id)
    assert again is not None and again.invoice_number != inv.invoice_number


def test_cannot_cancel_paid_invoice(invoices, completed_order):
    inv, _ = invoices.create_from_order(completed_order.id)
    invoices.add_payment(inv.id, 100, "cash")
    ok, msg = invoices.cancel_invoice(inv.id)
    assert not ok and "payments" in msg


def test_reading_invoices_does_not_write(db, invoices, completed_order):
    invoices.create_from_order(completed_order.id)
    invoices.get_all()
    assert not db.dirty and not db.new


def test_statistics(invoices, completed_order):
    inv, _ = invoices.create_from_order(completed_order.id, tax_rate=0)
    invoices.add_payment(inv.id, 600, "cash")
    stats = invoices.get_statistics()
    assert stats["total_invoiced"] == Decimal("1200.00")
    assert stats["total_paid"] == Decimal("600.00")
    assert stats["collection_rate"] == 50.0
