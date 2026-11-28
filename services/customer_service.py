"""Customers, and the CRM around them: timeline, notes, follow-up tasks, at-risk list."""

from dataclasses import dataclass
from datetime import date, datetime, timedelta

from sqlalchemy import func, or_
from sqlalchemy.orm import Session

import config
from database.models import (
    ZERO,
    Customer,
    CustomerActivity,
    CustomerType,
    InvoiceStatus,
    ServiceOrder,
    money,
    utcnow,
)
from services.gst import validate_gstin
from services.service_order_service import QUOTE_STATUSES
from utils.validators import validate_email, validate_phone

_EDITABLE = ("name", "phone", "email", "address", "customer_type", "gstin", "notes")


@dataclass
class TimelineEvent:
    at: datetime
    icon: str
    title: str
    detail: str = ""


class CustomerService:
    def __init__(self, db: Session):
        self.db = db

    # ── Queries ──────────────────────────────────────────────────────────────

    def get_all(self, skip: int = 0, limit: int = 100) -> list[Customer]:
        return (
            self.db.query(Customer)
            .order_by(Customer.created_at.desc())
            .offset(skip)
            .limit(limit)
            .all()
        )

    def get_by_id(self, customer_id: int) -> Customer | None:
        return self.db.get(Customer, customer_id)

    def search(self, query: str) -> list[Customer]:
        term = f"%{query.strip()}%"
        return (
            self.db.query(Customer)
            .filter(
                or_(
                    Customer.name.ilike(term),
                    Customer.phone.ilike(term),
                    Customer.email.ilike(term),
                )
            )
            .order_by(Customer.name)
            .all()
        )

    def get_by_type(self, customer_type: str) -> list[Customer]:
        return (
            self.db.query(Customer)
            .filter(Customer.customer_type == customer_type)
            .order_by(Customer.name)
            .all()
        )

    def get_recent(self, limit: int = 10) -> list[Customer]:
        return self.db.query(Customer).order_by(Customer.created_at.desc()).limit(limit).all()

    def get_count(self) -> int:
        return self.db.query(Customer).count()

    def count_new_since(self, days: int) -> int:
        since = utcnow() - timedelta(days=days)
        return self.db.query(Customer).filter(Customer.created_at >= since).count()

    def get_service_history(self, customer_id: int) -> dict:
        """Lifetime summary: visits, last visit, amount billed and paid, balance."""
        customer = self.get_by_id(customer_id)
        if not customer:
            return {}
        invoices = [i for i in customer.invoices if i.status != InvoiceStatus.CANCELLED]
        billed = sum((money(i.total_amount) for i in invoices), ZERO)
        paid = sum((min(i.amount_paid, money(i.total_amount)) for i in invoices), ZERO)
        visits = [o for o in customer.service_orders if o.status not in QUOTE_STATUSES]
        return {
            "customer": customer,
            "total_orders": len(visits),
            "last_visit": max((o.created_at for o in visits), default=None),
            "total_spent": billed,
            "total_paid": paid,
            "balance": max(billed - paid, ZERO),
            "average_bill": billed / len(invoices) if invoices else ZERO,
            "orders": customer.service_orders,
            "invoices": customer.invoices,
        }

    def timeline(self, customer: Customer) -> list[TimelineEvent]:
        """Everything that happened with a customer, newest first."""
        rs = config.app_config.CURRENCY_SYMBOL
        events = [
            TimelineEvent(
                o.created_at,
                "📝" if o.status in QUOTE_STATUSES else "🔧",
                f"{'Estimate' if o.status in QUOTE_STATUSES else 'Work order'} {o.order_number}",
                f"{o.vehicle.display_name if o.vehicle else ''} · {o.status.replace('_', ' ')} · "
                f"{rs}{money(o.total_amount):,.2f}",
            )
            for o in customer.service_orders
        ]
        for inv in customer.invoices:
            events.append(TimelineEvent(inv.created_at, "🧾", f"Invoice {inv.invoice_number}",
                                        f"{rs}{money(inv.total_amount):,.2f} · {inv.status}"))  # fmt: skip
            events += [
                TimelineEvent(
                    p.paid_at, "💰", f"Payment {rs}{money(p.amount):,.2f}", p.payment_method
                )
                for p in inv.payments
            ]
        for vehicle in customer.vehicles:
            events += [
                TimelineEvent(
                    r.sent_at, "🔔", f"Service reminder ({r.channel})", vehicle.display_name
                )
                for r in vehicle.reminders
            ]
        for a in customer.activities:
            if a.kind == "note":
                events.append(TimelineEvent(a.created_at, "🗒️", "Note", a.text))
            else:
                state = f"done {a.done_at:%d %b}" if a.done_at else f"due {a.due_date:%d %b %Y}"
                events.append(
                    TimelineEvent(
                        a.created_at, "✅" if a.done_at else "📌", f"Task: {a.text}", state
                    )
                )
        return sorted(events, key=lambda e: e.at, reverse=True)

    def at_risk(self, days: int | None = None) -> list[tuple[Customer, datetime]]:
        """Customers whose last visit was more than `days` ago (default AT_RISK_DAYS)."""
        cutoff = utcnow() - timedelta(days=days or config.app_config.AT_RISK_DAYS)
        last_visit = func.max(ServiceOrder.created_at)
        rows = (
            self.db.query(Customer, last_visit)
            .join(ServiceOrder, ServiceOrder.customer_id == Customer.id)
            .filter(ServiceOrder.status.notin_(QUOTE_STATUSES))
            .group_by(Customer.id)
            .having(last_visit < cutoff)
            .order_by(last_visit)
            .all()
        )
        return [(customer, seen) for customer, seen in rows]

    def open_tasks(self, until: date | None = None) -> list[CustomerActivity]:
        """Open follow-up tasks for all customers, soonest first (optionally due by `until`)."""
        query = self.db.query(CustomerActivity).filter(
            CustomerActivity.kind == "task", CustomerActivity.done_at.is_(None)
        )
        if until:
            query = query.filter(CustomerActivity.due_date <= until)
        return query.order_by(CustomerActivity.due_date).all()

    # ── Commands ─────────────────────────────────────────────────────────────

    def create(
        self,
        name: str,
        phone: str | None = None,
        email: str | None = None,
        address: str | None = None,
        customer_type: str = CustomerType.REGULAR,
        notes: str | None = None,
        gstin: str | None = None,
    ) -> tuple[Customer | None, str]:
        data = {
            "name": name,
            "phone": phone,
            "email": email,
            "address": address,
            "customer_type": customer_type,
            "gstin": gstin,
            "notes": notes,
        }
        data, error = self._clean(data)
        if error:
            return None, error
        customer = Customer(**data)
        self.db.add(customer)
        self.db.commit()
        return customer, f"Customer '{customer.name}' created"

    def update(self, customer_id: int, **changes) -> tuple[Customer | None, str]:
        customer = self.get_by_id(customer_id)
        if not customer:
            return None, "Customer not found"
        current = {field: getattr(customer, field) for field in _EDITABLE}
        current.update({k: v for k, v in changes.items() if k in _EDITABLE})
        data, error = self._clean(current, exclude_id=customer_id)
        if error:
            return None, error
        for field, value in data.items():
            setattr(customer, field, value)
        self.db.commit()
        return customer, "Customer updated"

    def delete(self, customer_id: int) -> tuple[bool, str]:
        customer = self.get_by_id(customer_id)
        if not customer:
            return False, "Customer not found"
        if customer.vehicles:
            return False, "Cannot delete a customer who has vehicles"
        if customer.service_orders:
            return False, "Cannot delete a customer with service history"
        self.db.delete(customer)
        self.db.commit()
        return True, "Customer deleted"

    def add_note(
        self, customer_id: int, text: str, author_id: int | None
    ) -> tuple[CustomerActivity | None, str]:
        return self._add_activity(customer_id, "note", text, author_id)

    def add_task(
        self, customer_id: int, text: str, due: date, author_id: int | None
    ) -> tuple[CustomerActivity | None, str]:
        if due is None:
            return None, "A follow-up needs a due date"
        return self._add_activity(customer_id, "task", text, author_id, due)

    def complete_task(self, activity_id: int) -> tuple[bool, str]:
        task = self.db.get(CustomerActivity, activity_id)
        if not task or task.kind != "task":
            return False, "Task not found"
        task.done_at = utcnow()
        self.db.commit()
        return True, "Follow-up done"

    def _add_activity(self, customer_id, kind, text, author_id, due=None):
        text = (text or "").strip()
        if not text:
            return None, "Write something first"
        if not self.get_by_id(customer_id):
            return None, "Customer not found"
        activity = CustomerActivity(
            customer_id=customer_id, kind=kind, text=text, due_date=due, author_id=author_id
        )
        self.db.add(activity)
        self.db.commit()
        return activity, "Follow-up added" if kind == "task" else "Note added"

    def _clean(self, data: dict, exclude_id: int | None = None) -> tuple[dict, str | None]:
        """Trim strings, validate, and check for a duplicate email."""
        data = {k: (v.strip() or None) if isinstance(v, str) else v for k, v in data.items()}
        if not data.get("name"):
            return data, "Customer name is required"
        if data.get("customer_type") not in set(CustomerType):
            return data, f"Customer type must be one of: {', '.join(CustomerType)}"
        if data.get("gstin"):
            data["gstin"] = data["gstin"].upper()
            ok, msg = validate_gstin(data["gstin"])
            if not ok:
                return data, msg
        if data.get("phone"):
            ok, msg = validate_phone(data["phone"])
            if not ok:
                return data, msg
        if data.get("email"):
            data["email"] = data["email"].lower()
            ok, msg = validate_email(data["email"])
            if not ok:
                return data, msg
            duplicate = self.db.query(Customer).filter(Customer.email == data["email"])
            if exclude_id:
                duplicate = duplicate.filter(Customer.id != exclude_id)
            if duplicate.first():
                return data, "A customer with this email already exists"
        return data, None
