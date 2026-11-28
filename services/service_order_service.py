"""Work orders and estimates: the status workflow, labour lines and parts (with stock).

An estimate is a work order in the "estimate" status: it has lines and totals, but its
parts don't touch stock until the customer approves (estimate -> pending).
"""

from datetime import date, timedelta
from decimal import Decimal

from sqlalchemy import update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

import config
from database.models import (
    ZERO,
    OrderPart,
    OrderStatus,
    Part,
    Role,
    ServiceItem,
    ServiceOrder,
    ServiceType,
    Vehicle,
    money,
    utcnow,
)
from services.gst import compute_tax
from services.numbering import daily_stem, next_document_number
from services.permissions import has_permission
from services.reminder_service import ReminderService

S = OrderStatus

# The status workflow. "invoiced" is only reached by creating an invoice
# (InvoiceService), and only left by cancelling that invoice.
ALLOWED_TRANSITIONS: dict[str, set[str]] = {
    S.ESTIMATE: {S.PENDING, S.DECLINED},  # approved -> becomes a real work order
    S.DECLINED: {S.ESTIMATE},  # customer changed their mind
    S.PENDING: {S.IN_PROGRESS, S.WAITING_PARTS, S.CANCELLED},
    S.IN_PROGRESS: {S.WAITING_PARTS, S.COMPLETED, S.CANCELLED},
    S.WAITING_PARTS: {S.IN_PROGRESS, S.CANCELLED},
    S.COMPLETED: {S.IN_PROGRESS},  # reopen if more work is needed
    S.INVOICED: set(),
    S.CANCELLED: {S.PENDING},  # reopen a cancelled order
}

ACTIVE_STATUSES = (S.PENDING, S.IN_PROGRESS, S.WAITING_PARTS)
QUOTE_STATUSES = (S.ESTIMATE, S.DECLINED)  # parts on these have NOT been taken from stock
EDITABLE_STATUSES = (S.ESTIMATE, *ACTIVE_STATUSES)  # lines can only change while work is open
_NUMBER_RETRIES = 3


class ServiceOrderService:
    STATUS_FLOW = list(S)  # every status, in workflow order (for filters and display)

    def __init__(self, db: Session):
        self.db = db

    # ── Queries ──────────────────────────────────────────────────────────────

    def get_all(self, skip: int = 0, limit: int = 100, status: str | None = None):
        query = self.db.query(ServiceOrder)
        if status:
            query = query.filter(ServiceOrder.status == status)
        return query.order_by(ServiceOrder.created_at.desc()).offset(skip).limit(limit).all()

    def get_by_id(self, order_id: int) -> ServiceOrder | None:
        return self.db.get(ServiceOrder, order_id)

    def get_by_number(self, order_number: str) -> ServiceOrder | None:
        return (
            self.db.query(ServiceOrder)
            .filter(ServiceOrder.order_number == order_number.strip().upper())
            .first()
        )

    def get_by_customer(self, customer_id: int) -> list[ServiceOrder]:
        return (
            self.db.query(ServiceOrder)
            .filter(ServiceOrder.customer_id == customer_id)
            .order_by(ServiceOrder.created_at.desc())
            .all()
        )

    def get_by_technician(self, technician_id: int) -> list[ServiceOrder]:
        return (
            self.db.query(ServiceOrder)
            .filter(ServiceOrder.technician_id == technician_id)
            .order_by(ServiceOrder.created_at.desc())
            .all()
        )

    def allowed_next_statuses(self, order: ServiceOrder) -> list[str]:
        return [s for s in self.STATUS_FLOW if s in ALLOWED_TRANSITIONS.get(order.status, set())]

    # ── Commands ─────────────────────────────────────────────────────────────

    def create(
        self,
        customer_id: int,
        vehicle_id: int,
        service_type_ids: list[int] | None = None,
        complaint: str | None = None,
        technician_id: int | None = None,
        estimated_completion: date | None = None,
        notes: str | None = None,
        odometer_km: int | None = None,
        estimate: bool = False,
    ) -> tuple[ServiceOrder | None, str]:
        """Create an order (or an estimate) and its labour lines in one transaction.

        `odometer_km` is the reading at check-in; it also updates the vehicle's mileage.
        """
        vehicle = self.db.get(Vehicle, vehicle_id)
        if not vehicle:
            return None, "Vehicle not found"
        if odometer_km is not None:
            if odometer_km < (vehicle.current_mileage or 0):
                return (
                    None,
                    f"Odometer can't be lower than the last reading ({vehicle.current_mileage:,} km)",
                )
            vehicle.current_mileage = odometer_km

        service_types = []
        if service_type_ids:
            service_types = (
                self.db.query(ServiceType).filter(ServiceType.id.in_(service_type_ids)).all()
            )
            if len(service_types) != len(set(service_type_ids)):
                return None, "One or more selected services no longer exist"

        for _ in range(_NUMBER_RETRIES):
            order = ServiceOrder(
                order_number=next_document_number(
                    self.db, ServiceOrder.order_number, daily_stem(config.app_config.ORDER_PREFIX)
                ),
                customer_id=customer_id,
                vehicle_id=vehicle_id,
                technician_id=technician_id,
                complaint=(complaint or "").strip() or None,
                estimated_completion=estimated_completion,
                notes=(notes or "").strip() or None,
                odometer_km=odometer_km,
                status=S.ESTIMATE if estimate else S.PENDING,
            )
            for st in service_types:
                order.service_items.append(_labour_line(st))
            order.calculate_totals()
            self.db.add(order)
            try:
                self.db.commit()
                kind = "Estimate" if estimate else "Work order"
                return order, f"{kind} {order.order_number} created"
            except IntegrityError:  # someone took this number a moment ago; try the next one
                self.db.rollback()
        return None, "Could not allocate an order number. Please try again."

    def update_status(
        self,
        order_id: int,
        new_status: str,
        diagnosis: str | None = None,
        actor: dict | None = None,
    ) -> tuple[ServiceOrder | None, str]:
        """Move an order along the workflow. `actor` is the logged-in user dict."""
        order = self.get_by_id(order_id)
        if not order:
            return None, "Work order not found"
        if denied := _check_can_update(order, actor):
            return None, denied
        if actor and actor.get("role") == Role.TECHNICIAN and new_status == S.CANCELLED:
            return None, "Technicians cannot cancel work orders"

        if new_status != order.status:
            if new_status not in ALLOWED_TRANSITIONS.get(order.status, set()):
                allowed = ", ".join(self.allowed_next_statuses(order)) or "none"
                return (
                    None,
                    f"Cannot move from '{order.status}' to '{new_status}'. Allowed: {allowed}",
                )
            if order.status == S.ESTIMATE and new_status == S.PENDING:
                # Approved: now the parts really leave the shelf, all or nothing.
                for line in order.order_parts:
                    if not self._take_stock(line.part_id, line.quantity):
                        self.db.rollback()
                        return None, f"Not enough {line.part.name} in stock to start this job"
            order.status = new_status
            order.completed_at = utcnow() if new_status == S.COMPLETED else None
            if new_status == S.COMPLETED and order.vehicle:
                ReminderService.schedule_next_service(order.vehicle, order.odometer_km)

        if diagnosis is not None:
            order.diagnosis = diagnosis.strip() or None
        order.calculate_totals()
        self.db.commit()
        return order, f"Status is now '{order.status}'"

    def add_part(
        self, order_id: int, part_id: int, quantity: int = 1, actor: dict | None = None
    ) -> tuple[OrderPart | None, str]:
        """Add a part to an open order (taking it from stock) or to an estimate (not yet)."""
        if quantity < 1:
            return None, "Quantity must be at least 1"
        order = self.get_by_id(order_id)
        if not order:
            return None, "Work order not found"
        if denied := _check_can_update(order, actor):
            return None, denied
        if order.status not in EDITABLE_STATUSES:
            return None, f"Parts can't be changed on a '{order.status}' order"

        part = self.db.get(Part, part_id)
        if not part or not part.is_active:
            return None, "Part not found"
        if order.status != S.ESTIMATE and not self._take_stock(part.id, quantity):
            return None, f"Insufficient stock. Available: {part.stock_quantity}"

        unit_price = money(part.selling_price)
        line = OrderPart(
            service_order_id=order.id,
            part_id=part.id,
            quantity=quantity,
            unit_price=unit_price,
            total_price=unit_price * quantity,
            gst_rate=part.gst_rate,
        )
        order.order_parts.append(line)
        order.calculate_totals()
        self.db.commit()
        return line, f"Added {quantity} × {part.name}"

    def remove_part(self, order_part_id: int, actor: dict | None = None) -> tuple[bool, str]:
        """Remove a part line from an open order and put it back in stock."""
        line = self.db.get(OrderPart, order_part_id)
        if not line:
            return False, "Part line not found"
        order = line.service_order
        if denied := _check_can_update(order, actor):
            return False, denied
        if order.status not in EDITABLE_STATUSES:
            return False, f"Parts can't be changed on a '{order.status}' order"

        if order.status not in QUOTE_STATUSES:
            self._return_stock(line.part_id, line.quantity)
        order.order_parts.remove(line)
        order.calculate_totals()
        self.db.commit()
        return True, f"Removed {line.part.name}"

    def delete(self, order_id: int) -> tuple[bool, str]:
        """Delete an estimate or a pending/cancelled order, returning any taken parts to stock."""
        order = self.get_by_id(order_id)
        if not order:
            return False, "Work order not found"
        if order.status not in (S.PENDING, S.CANCELLED, *QUOTE_STATUSES):
            return False, "Only estimates and pending or cancelled orders can be deleted"
        if order.status not in QUOTE_STATUSES:
            for line in order.order_parts:
                self._return_stock(line.part_id, line.quantity)
        self.db.delete(order)
        self.db.commit()
        return True, "Work order deleted"

    def estimate_text(self, order: ServiceOrder) -> str:
        """The estimate as a WhatsApp-ready message (itemised, with GST)."""
        tax = compute_tax(order, order.customer.gstin if order.customer else None)
        rs = config.app_config.CURRENCY_SYMBOL
        lines = [f"- {i.description}: {rs}{money(i.labor_cost):,.2f}" for i in order.service_items]
        lines += [
            f"- {p.part.name} x{p.quantity}: {rs}{money(p.total_price):,.2f}"
            for p in order.order_parts
        ]
        vehicle = order.vehicle.display_name if order.vehicle else "your vehicle"
        return "\n".join(
            [
                f"Estimate {order.order_number} from {config.app_config.COMPANY_NAME} for {vehicle}:",
                *lines,
                f"Subtotal {rs}{tax.subtotal:,.2f} + GST {rs}{tax.total_tax:,.2f}",
                f"*Total {rs}{tax.total:,.2f}*",
                "Reply YES to approve and we'll book it in.",
            ]
        )

    # ── Stock (atomic: safe even if two people sell the last unit at once) ───

    def _take_stock(self, part_id: int, quantity: int) -> bool:
        result = self.db.execute(
            update(Part)
            .where(Part.id == part_id, Part.stock_quantity >= quantity)
            .values(stock_quantity=Part.stock_quantity - quantity)
        )
        return result.rowcount == 1

    def _return_stock(self, part_id: int, quantity: int) -> None:
        self.db.execute(
            update(Part)
            .where(Part.id == part_id)
            .values(stock_quantity=Part.stock_quantity + quantity)
        )

    # ── Stats ────────────────────────────────────────────────────────────────

    def get_statistics(self, days: int = 30) -> dict:
        since = utcnow() - timedelta(days=days)
        orders = self.db.query(ServiceOrder).filter(ServiceOrder.created_at >= since).all()
        billable = [o for o in orders if o.status in (S.COMPLETED, S.INVOICED)]
        revenue = sum((money(o.total_amount) for o in billable), ZERO)
        return {
            "total_orders": len(orders),
            "status_breakdown": {s.value: sum(o.status == s for o in orders) for s in S},
            "total_revenue": revenue,
            "average_order_value": revenue / len(billable) if billable else ZERO,
            "period_days": days,
        }

    def get_count(self, status: str | None = None) -> int:
        query = self.db.query(ServiceOrder)
        if status:
            query = query.filter(ServiceOrder.status == status)
        return query.count()

    def get_active_count(self) -> int:
        return self.db.query(ServiceOrder).filter(ServiceOrder.status.in_(ACTIVE_STATUSES)).count()


def _labour_line(service_type: ServiceType) -> ServiceItem:
    """A labour line priced from the service catalog."""
    hours = Decimal(str(service_type.standard_hours or 0))
    price = money(service_type.base_price)
    return ServiceItem(
        service_type=service_type,
        description=service_type.name,
        labor_hours=hours,
        labor_rate=money(price / hours) if hours > 0 else price,
        labor_cost=price,
        gst_rate=service_type.gst_rate,
        status="pending",
    )


def _check_can_update(order: ServiceOrder, actor: dict | None) -> str | None:
    """None if `actor` may change this order, otherwise the reason they can't."""
    if actor is None or has_permission(actor.get("role"), "orders"):
        return None
    if has_permission(actor.get("role"), "update_own_orders"):
        if order.status in QUOTE_STATUSES:
            return "Only the front office can change estimates"
        if order.technician_id and order.technician_id == actor.get("technician_id"):
            return None
        return "You can only update work orders assigned to you"
    return "You don't have permission to change work orders"
