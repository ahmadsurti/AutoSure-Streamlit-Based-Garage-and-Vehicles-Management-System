"""Work-order rules: creation, status workflow, stock, technician restrictions."""

from datetime import date
from decimal import Decimal

import pytest

from database.models import OrderStatus as S
from services.service_order_service import ServiceOrderService

MANAGER = {"role": "manager"}
CASHIER = {"role": "cashier"}


def tech_user(technician):
    return {"role": "technician", "technician_id": technician.id}


@pytest.fixture
def orders(db):
    return ServiceOrderService(db)


@pytest.fixture
def order(orders, shop):
    o, _ = orders.create(shop.customer.id, shop.vehicle.id, [shop.oil.id, shop.wash.id])
    return o


def test_create_prices_labour_from_catalogue(order):
    assert order.order_number.startswith(f"WO-{date.today():%Y%m%d}-")
    assert len(order.service_items) == 2
    assert order.labor_total == Decimal("1400.00")
    assert order.total_amount == Decimal("1400.00")
    assert order.status == S.PENDING


def test_order_numbers_are_sequential(orders, shop):
    a, _ = orders.create(shop.customer.id, shop.vehicle.id)
    b, _ = orders.create(shop.customer.id, shop.vehicle.id)
    assert int(b.order_number[-4:]) == int(a.order_number[-4:]) + 1


def test_create_rejects_unknown_service(orders, shop):
    order, msg = orders.create(shop.customer.id, shop.vehicle.id, [9999])
    assert order is None and "no longer exist" in msg


# ── Status workflow ──────────────────────────────────────────────────────────


def test_happy_path(orders, order):
    for status in (S.IN_PROGRESS, S.COMPLETED):
        _, msg = orders.update_status(order.id, status)
    assert order.status == S.COMPLETED and order.completed_at is not None


@pytest.mark.parametrize("target", [S.COMPLETED, S.INVOICED])
def test_cannot_skip_steps(orders, order, target):
    updated, msg = orders.update_status(order.id, target)
    assert updated is None and "Cannot move" in msg
    assert order.status == S.PENDING


def test_reopening_clears_completed_at(orders, order):
    orders.update_status(order.id, S.IN_PROGRESS)
    orders.update_status(order.id, S.COMPLETED)
    orders.update_status(order.id, S.IN_PROGRESS)
    assert order.completed_at is None


def test_allowed_next_statuses(orders, order):
    assert orders.allowed_next_statuses(order) == [S.IN_PROGRESS, S.WAITING_PARTS, S.CANCELLED]


def test_technician_can_update_only_own_orders(orders, order, shop):
    order.technician_id = shop.tech.id
    _, msg = orders.update_status(order.id, S.IN_PROGRESS, actor=tech_user(shop.other_tech))
    assert "assigned to you" in msg
    updated, _ = orders.update_status(order.id, S.IN_PROGRESS, actor=tech_user(shop.tech))
    assert updated.status == S.IN_PROGRESS


def test_technician_cannot_cancel(orders, order, shop):
    order.technician_id = shop.tech.id
    updated, msg = orders.update_status(order.id, S.CANCELLED, actor=tech_user(shop.tech))
    assert updated is None and "cannot cancel" in msg


def test_cashier_cannot_change_orders(orders, order):
    updated, msg = orders.update_status(order.id, S.IN_PROGRESS, actor=CASHIER)
    assert updated is None and "permission" in msg


# ── Parts and stock ──────────────────────────────────────────────────────────


def test_add_part_takes_stock_and_updates_total(orders, order, shop):
    line, _ = orders.add_part(order.id, shop.part.id, 2, actor=MANAGER)
    assert line.total_price == Decimal("4000.00")
    assert shop.part.stock_quantity == 8
    assert order.total_amount == Decimal("5400.00")


@pytest.mark.parametrize("qty", [0, -5])
def test_add_part_rejects_non_positive_quantity(orders, order, shop, qty):
    line, msg = orders.add_part(order.id, shop.part.id, qty)
    assert line is None and "at least 1" in msg
    assert shop.part.stock_quantity == 10  # a negative quantity used to ADD stock


def test_add_part_rejects_insufficient_stock(orders, order, shop):
    line, msg = orders.add_part(order.id, shop.part.id, 11)
    assert line is None and "Available: 10" in msg


def test_parts_locked_once_completed(orders, order, shop):
    line, _ = orders.add_part(order.id, shop.part.id, 1)
    orders.update_status(order.id, S.IN_PROGRESS)
    orders.update_status(order.id, S.COMPLETED)
    added, msg = orders.add_part(order.id, shop.part.id, 1)
    assert added is None and "can't be changed" in msg
    removed, _ = orders.remove_part(line.id)
    assert removed is False
    assert shop.part.stock_quantity == 9


def test_remove_part_returns_stock(orders, order, shop):
    line, _ = orders.add_part(order.id, shop.part.id, 3)
    ok, _ = orders.remove_part(line.id)
    assert ok and shop.part.stock_quantity == 10
    assert order.total_amount == Decimal("1400.00")


def test_delete_pending_order_returns_stock(orders, order, shop):
    orders.add_part(order.id, shop.part.id, 4)
    ok, _ = orders.delete(order.id)
    assert ok and shop.part.stock_quantity == 10


def test_cannot_delete_started_order(orders, order):
    orders.update_status(order.id, S.IN_PROGRESS)
    ok, msg = orders.delete(order.id)
    assert not ok


def test_statistics(orders, order):
    orders.update_status(order.id, S.IN_PROGRESS)
    orders.update_status(order.id, S.COMPLETED)
    stats = orders.get_statistics()
    assert stats["total_orders"] == 1
    assert stats["status_breakdown"]["completed"] == 1
    assert stats["total_revenue"] == Decimal("1400.00")
