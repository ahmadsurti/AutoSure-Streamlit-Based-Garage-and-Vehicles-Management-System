"""Phase 2: estimates, GST, customer 360 and purchase orders."""

from datetime import date, timedelta
from decimal import Decimal

import pytest

from database.models import CustomerActivity, Part, PurchaseOrderStatus, ServiceOrder
from database.models import OrderStatus as S
from services.customer_service import CustomerService
from services.gst import amount_in_words, compute_tax, financial_year, validate_gstin
from services.inventory_service import InventoryService
from services.service_order_service import ServiceOrderService

TODAY = date.today()


@pytest.fixture
def orders(db):
    return ServiceOrderService(db)


@pytest.fixture
def estimate(orders, shop):
    quote, _ = orders.create(shop.customer.id, shop.vehicle.id, [shop.oil.id], estimate=True)
    orders.add_part(quote.id, shop.part.id, 3)
    return quote


# ── A3: estimates ────────────────────────────────────────────────────────────


def test_estimate_does_not_touch_stock_until_approved(orders, estimate, shop):
    assert estimate.status == S.ESTIMATE and estimate.total_amount == Decimal("7200.00")
    assert shop.part.stock_quantity == 10
    orders.update_status(estimate.id, S.PENDING)  # customer said yes
    assert estimate.status == S.PENDING and shop.part.stock_quantity == 7


def test_approval_is_all_or_nothing_on_stock(db, orders, estimate, shop):
    shop.part.stock_quantity = 2  # the quote needs 3
    db.commit()
    updated, msg = orders.update_status(estimate.id, S.PENDING)
    assert updated is None and "Not enough" in msg
    db.refresh(estimate)
    assert estimate.status == S.ESTIMATE and db.get(Part, shop.part.id).stock_quantity == 2


def test_estimates_can_quote_out_of_stock_parts(db, orders, estimate, shop):
    shop.part.stock_quantity = 0
    db.commit()
    line, _ = orders.add_part(estimate.id, shop.part.id, 5)
    assert line is not None


def test_decline_and_delete_never_change_stock(orders, estimate, shop):
    orders.update_status(estimate.id, S.DECLINED)
    assert orders.allowed_next_statuses(estimate) == [S.ESTIMATE]
    ok, _ = orders.delete(estimate.id)
    assert ok and shop.part.stock_quantity == 10


def test_technician_cannot_approve_estimates(orders, estimate, shop):
    estimate.technician_id = shop.tech.id
    actor = {"role": "technician", "technician_id": shop.tech.id}
    updated, msg = orders.update_status(estimate.id, S.PENDING, actor=actor)
    assert updated is None and "front office" in msg


def test_estimate_message(orders, estimate):
    text = orders.estimate_text(estimate)
    assert estimate.order_number in text and "Oil Change" in text and "Brake Pads x3" in text
    assert "Total" in text and "Reply YES" in text


def test_lines_snapshot_their_gst_rate(db, orders, shop):
    shop.part.gst_rate = Decimal("0.28")
    db.commit()
    order, _ = orders.create(shop.customer.id, shop.vehicle.id, [shop.oil.id])
    line, _ = orders.add_part(order.id, shop.part.id, 1)
    shop.part.gst_rate = Decimal("0.18")  # a later catalogue change doesn't rewrite history
    assert line.gst_rate == Decimal("0.28") and order.service_items[0].gst_rate == Decimal("0.18")


def test_stock_take_is_atomic(db, orders, shop):
    """The conditional UPDATE refuses to go below zero even if the session's view is stale."""
    order, _ = orders.create(shop.customer.id, shop.vehicle.id)
    db.execute(Part.__table__.update().values(stock_quantity=1))  # someone else sold 9
    line, msg = orders.add_part(order.id, shop.part.id, 2)
    assert line is None and "Insufficient" in msg


# ── A5: GST ──────────────────────────────────────────────────────────────────


def test_mixed_rates_and_split(orders, shop, db):
    shop.part.gst_rate = Decimal("0.28")
    db.commit()
    order, _ = orders.create(shop.customer.id, shop.vehicle.id, [shop.oil.id])  # 1200 @18%
    orders.add_part(order.id, shop.part.id, 1)  # 2000 @28%
    tax = compute_tax(order)
    assert tax.tax_by_rate == {
        Decimal("0.18"): Decimal("216.00"),
        Decimal("0.28"): Decimal("560.00"),
    }
    assert (tax.cgst, tax.sgst, tax.igst) == (Decimal("388.00"), Decimal("388.00"), 0)
    assert tax.total == Decimal("3976.00")
    assert compute_tax(order, "27AAPFU0939F1ZV").igst == Decimal("776.00")


@pytest.mark.parametrize(
    ("amount", "words"),
    [
        (Decimal("1416"), "Rupees One Thousand Four Hundred Sixteen Only"),
        (Decimal("250000.50"), "Rupees Two Lakh Fifty Thousand and Fifty Paise Only"),
        (Decimal("12000000"), "Rupees One Crore Twenty Lakh Only"),
    ],
)
def test_amount_in_words(amount, words):
    assert amount_in_words(amount) == words


def test_financial_year():
    assert financial_year(date(2026, 4, 1)) == "26-27"
    assert financial_year(date(2027, 3, 31)) == "26-27"


@pytest.mark.parametrize(
    ("gstin", "ok"), [("24AABCG1234A1Z5", True), ("24AABCG1234A1X5", False), ("123", False)]
)
def test_gstin_format(gstin, ok):
    assert validate_gstin(gstin)[0] is ok


def test_customer_gstin_is_validated(db):
    svc = CustomerService(db)
    assert svc.create("Fleet Co", gstin="bad")[0] is None
    customer, _ = svc.create("Fleet Co", gstin="24aabcg1234a1z5")
    assert customer.gstin == "24AABCG1234A1Z5"


# ── A4: customer 360 ─────────────────────────────────────────────────────────


def test_notes_tasks_and_follow_up_list(db, shop):
    svc = CustomerService(db)
    svc.add_note(shop.customer.id, "Prefers mornings", None)
    task, _ = svc.add_task(shop.customer.id, "Call back", TODAY - timedelta(days=1), None)
    later, _ = svc.add_task(shop.customer.id, "Send offer", TODAY + timedelta(days=5), None)
    assert svc.add_note(shop.customer.id, "  ", None)[0] is None
    assert svc.open_tasks(until=TODAY) == [task]
    svc.complete_task(task.id)
    assert svc.open_tasks() == [later]
    assert db.query(CustomerActivity).count() == 3


def test_timeline_has_everything_newest_first(db, orders, shop):
    svc = CustomerService(db)
    orders.create(shop.customer.id, shop.vehicle.id, [shop.oil.id])
    svc.add_note(shop.customer.id, "Called", None)
    events = svc.timeline(shop.customer)
    assert {e.icon for e in events} >= {"🔧", "🗒️"}
    assert events == sorted(events, key=lambda e: e.at, reverse=True)


def test_at_risk_customers(db, orders, shop):
    svc = CustomerService(db)
    order, _ = orders.create(shop.customer.id, shop.vehicle.id)
    assert svc.at_risk() == []
    order.created_at = order.created_at - timedelta(days=200)
    db.commit()
    [(customer, _)] = svc.at_risk()
    assert customer.id == shop.customer.id
    estimate, _ = orders.create(shop.customer.id, shop.vehicle.id, estimate=True)
    assert len(svc.at_risk()) == 1  # an estimate is not a visit


# ── A6: purchase orders ──────────────────────────────────────────────────────


def test_purchase_order_flow(db, shop):
    shop.part.stock_quantity, shop.part.reorder_level = 2, 5
    shop.part.supplier, shop.part.cost_price = "Bosch", Decimal("1100")
    db.commit()
    inv = InventoryService(db)
    [(part, qty)] = inv.reorder_suggestions()["Bosch"]
    assert part.id == shop.part.id and qty == 8  # refill to 2x reorder level

    po, _ = inv.create_purchase_order("Bosch", [(part.id, qty)], created_by=None)
    assert po.po_number.startswith("PO/") and po.total == Decimal("8800.00")
    assert "Brake Pads" in inv.purchase_order_text(po)

    po.lines[0].unit_cost = Decimal("1050")  # supplier gave a better price
    received, _ = inv.receive_purchase_order(po.id)
    assert received.status == PurchaseOrderStatus.RECEIVED
    db.refresh(shop.part)
    assert shop.part.stock_quantity == 10 and shop.part.cost_price == Decimal("1050.00")
    assert inv.receive_purchase_order(po.id)[0] is None  # can't receive twice


def test_purchase_order_validation_and_cancel(db, shop):
    inv = InventoryService(db)
    assert inv.create_purchase_order("", [(shop.part.id, 1)], None)[0] is None
    assert inv.create_purchase_order("Bosch", [(shop.part.id, -1)], None)[0] is None
    assert inv.create_purchase_order("Bosch", [(999, 1)], None)[0] is None
    po, _ = inv.create_purchase_order("Bosch", [(shop.part.id, 4)], None)
    ok, _ = inv.cancel_purchase_order(po.id)
    assert ok and inv.receive_purchase_order(po.id)[0] is None
    assert db.query(ServiceOrder).count() == 0
