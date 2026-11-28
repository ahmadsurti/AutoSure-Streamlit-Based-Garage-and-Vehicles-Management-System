"""Customers."""

from datetime import timedelta

from sqlalchemy import or_
from sqlalchemy.orm import Session

from database.models import ZERO, Customer, CustomerType, money, utcnow
from utils.validators import validate_email, validate_phone

_EDITABLE = ("name", "phone", "email", "address", "customer_type", "notes")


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
        """Lifetime summary: orders, amount billed, amount paid, balance."""
        customer = self.get_by_id(customer_id)
        if not customer:
            return {}
        invoices = [i for i in customer.invoices if i.status != "cancelled"]
        billed = sum((money(i.total_amount) for i in invoices), ZERO)
        paid = sum((i.amount_paid for i in invoices), ZERO)
        return {
            "customer": customer,
            "total_orders": len(customer.service_orders),
            "total_spent": billed,
            "total_paid": paid,
            "balance": max(billed - paid, ZERO),
            "orders": customer.service_orders,
            "invoices": customer.invoices,
        }

    # ── Commands ─────────────────────────────────────────────────────────────

    def create(
        self,
        name: str,
        phone: str | None = None,
        email: str | None = None,
        address: str | None = None,
        customer_type: str = CustomerType.REGULAR,
        notes: str | None = None,
    ) -> tuple[Customer | None, str]:
        data = {
            "name": name,
            "phone": phone,
            "email": email,
            "address": address,
            "customer_type": customer_type,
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

    def _clean(self, data: dict, exclude_id: int | None = None) -> tuple[dict, str | None]:
        """Trim strings, validate, and check for a duplicate email."""
        data = {k: (v.strip() or None) if isinstance(v, str) else v for k, v in data.items()}
        if not data.get("name"):
            return data, "Customer name is required"
        if data.get("customer_type") not in set(CustomerType):
            return data, f"Customer type must be one of: {', '.join(CustomerType)}"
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
