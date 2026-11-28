"""ORM models. These classes are the single source of truth for the database schema."""

from datetime import UTC, datetime
from decimal import Decimal
from enum import StrEnum

from sqlalchemy import (
    DECIMAL,
    Boolean,
    Column,
    Date,
    DateTime,
    ForeignKey,
    Integer,
    String,
    Text,
    false,
)
from sqlalchemy.orm import relationship

from database.connection import Base

ZERO = Decimal("0.00")


def utcnow() -> datetime:
    """Naive UTC timestamp (what the DateTime columns store)."""
    return datetime.now(UTC).replace(tzinfo=None)


def money(value) -> Decimal:
    """Any number -> Decimal rounded to paise. Never do money maths with floats."""
    return Decimal(str(value or 0)).quantize(Decimal("0.01"))


# ── Allowed values for string columns ────────────────────────────────────────


class Role(StrEnum):
    ADMIN = "admin"
    MANAGER = "manager"
    TECHNICIAN = "technician"
    CASHIER = "cashier"


class CustomerType(StrEnum):
    REGULAR = "regular"
    VIP = "vip"
    WHOLESALE = "wholesale"


class OrderStatus(StrEnum):
    ESTIMATE = "estimate"  # a quote: no stock taken until the customer approves
    PENDING = "pending"
    IN_PROGRESS = "in_progress"
    WAITING_PARTS = "waiting_parts"
    COMPLETED = "completed"
    INVOICED = "invoiced"
    DECLINED = "declined"  # customer said no to the estimate
    CANCELLED = "cancelled"


class InvoiceStatus(StrEnum):
    UNPAID = "unpaid"
    PARTIAL = "partial"
    PAID = "paid"
    CANCELLED = "cancelled"


# ── Models ───────────────────────────────────────────────────────────────────


class User(Base):
    """A person who can log in. Technician users are linked to their Technician record."""

    __tablename__ = "users"

    id = Column(Integer, primary_key=True)
    username = Column(String(50), unique=True, nullable=False)
    email = Column(String(100), unique=True, nullable=False)
    password_hash = Column(String(255), nullable=False)
    full_name = Column(String(100), nullable=False)
    role = Column(String(20), nullable=False)
    is_active = Column(Boolean, default=True)
    technician_id = Column(Integer, ForeignKey("technicians.id", ondelete="SET NULL"))
    last_login = Column(DateTime)
    created_at = Column(DateTime, default=utcnow)
    updated_at = Column(DateTime, default=utcnow, onupdate=utcnow)

    payments_received = relationship("Payment", back_populates="receiver")
    technician = relationship("Technician")

    def __repr__(self):
        return f"<User {self.username} ({self.role})>"


class Customer(Base):
    __tablename__ = "customers"

    id = Column(Integer, primary_key=True)
    name = Column(String(100), nullable=False)
    phone = Column(String(20))
    email = Column(String(100))
    address = Column(Text)
    customer_type = Column(String(20), default=CustomerType.REGULAR)
    gstin = Column(String(15))  # business customers' GST number (B2B invoices)
    notes = Column(Text)
    created_at = Column(DateTime, default=utcnow)
    updated_at = Column(DateTime, default=utcnow, onupdate=utcnow)

    vehicles = relationship("Vehicle", back_populates="customer")
    service_orders = relationship("ServiceOrder", back_populates="customer")
    invoices = relationship("Invoice", back_populates="customer")
    activities = relationship(
        "CustomerActivity", back_populates="customer", order_by="CustomerActivity.created_at.desc()"
    )

    def __repr__(self):
        return f"<Customer {self.id} {self.name}>"


class Vehicle(Base):
    __tablename__ = "vehicles"

    id = Column(Integer, primary_key=True)
    customer_id = Column(Integer, ForeignKey("customers.id", ondelete="SET NULL"))
    make = Column(String(50), nullable=False)
    model = Column(String(50), nullable=False)
    year = Column(Integer)
    vin = Column(String(17), unique=True)
    license_plate = Column(String(20), unique=True)
    color = Column(String(30))
    current_mileage = Column(Integer)
    notes = Column(Text)
    created_at = Column(DateTime, default=utcnow)

    # Service schedule (set automatically when a work order is completed; editable).
    last_service_date = Column(Date)
    next_service_date = Column(Date, index=True)
    next_service_km = Column(Integer)
    remind_after = Column(Date)  # snoozed: don't show in reminders before this date
    reminders_opt_out = Column(Boolean, default=False, nullable=False, server_default=false())

    customer = relationship("Customer", back_populates="vehicles")
    service_orders = relationship("ServiceOrder", back_populates="vehicle")
    reminders = relationship(
        "ServiceReminder", back_populates="vehicle", order_by="ServiceReminder.sent_at.desc()"
    )

    @property
    def display_name(self) -> str:
        return f"{self.year or ''} {self.make} {self.model}".strip()

    def __repr__(self):
        return f"<Vehicle {self.id} {self.display_name} {self.license_plate}>"


class Technician(Base):
    __tablename__ = "technicians"

    id = Column(Integer, primary_key=True)
    name = Column(String(100), nullable=False)
    employee_id = Column(String(20), unique=True)
    specialty = Column(String(100))
    hourly_rate = Column(DECIMAL(10, 2))
    phone = Column(String(20))
    is_active = Column(Boolean, default=True)
    created_at = Column(DateTime, default=utcnow)

    service_orders = relationship("ServiceOrder", back_populates="technician")

    def __repr__(self):
        return f"<Technician {self.id} {self.name}>"


class ServiceType(Base):
    """Catalog of services the workshop offers (e.g. "Wheel Alignment", 1.0 h, ₹1000)."""

    __tablename__ = "service_types"

    id = Column(Integer, primary_key=True)
    name = Column(String(100), nullable=False)
    description = Column(Text)
    category = Column(String(50))
    standard_hours = Column(DECIMAL(5, 2), default=1)
    base_price = Column(DECIMAL(10, 2))
    sac_code = Column(String(8), default="9987")  # GST services code: 9987 = vehicle repair
    gst_rate = Column(DECIMAL(5, 4), default=Decimal("0.18"), server_default="0.18", nullable=False)
    is_active = Column(Boolean, default=True)

    service_items = relationship("ServiceItem", back_populates="service_type")

    def __repr__(self):
        return f"<ServiceType {self.id} {self.name}>"


class Part(Base):
    __tablename__ = "parts"

    id = Column(Integer, primary_key=True)
    sku = Column(String(50), unique=True, nullable=False)
    name = Column(String(150), nullable=False)
    category = Column(String(50))
    description = Column(Text)
    cost_price = Column(DECIMAL(10, 2))
    selling_price = Column(DECIMAL(10, 2), nullable=False)
    stock_quantity = Column(Integer, default=0)
    reorder_level = Column(Integer, default=10)
    location = Column(String(50))
    supplier = Column(String(100))
    hsn_code = Column(String(8))  # GST goods code, e.g. 8708 (vehicle parts), 2710 (oils)
    gst_rate = Column(DECIMAL(5, 4), default=Decimal("0.18"), server_default="0.18", nullable=False)
    is_active = Column(Boolean, default=True)
    created_at = Column(DateTime, default=utcnow)
    updated_at = Column(DateTime, default=utcnow, onupdate=utcnow)

    order_parts = relationship("OrderPart", back_populates="part")

    @property
    def is_low_stock(self) -> bool:
        return self.stock_quantity <= self.reorder_level

    def __repr__(self):
        return f"<Part {self.sku} stock={self.stock_quantity}>"


class ServiceOrder(Base):
    """A work order: one vehicle visit, with labour lines (ServiceItem) and parts (OrderPart)."""

    __tablename__ = "service_orders"

    id = Column(Integer, primary_key=True)
    order_number = Column(String(30), unique=True, nullable=False)
    customer_id = Column(Integer, ForeignKey("customers.id"))
    vehicle_id = Column(Integer, ForeignKey("vehicles.id"))
    technician_id = Column(Integer, ForeignKey("technicians.id", ondelete="SET NULL"))
    status = Column(String(20), default=OrderStatus.PENDING, nullable=False)
    complaint = Column(Text)
    diagnosis = Column(Text)
    labor_total = Column(DECIMAL(10, 2), default=0)
    parts_total = Column(DECIMAL(10, 2), default=0)
    total_amount = Column(DECIMAL(10, 2), default=0)
    notes = Column(Text)
    odometer_km = Column(Integer)  # reading when the vehicle came in
    estimated_completion = Column(Date)
    created_at = Column(DateTime, default=utcnow)
    updated_at = Column(DateTime, default=utcnow, onupdate=utcnow)
    completed_at = Column(DateTime)

    customer = relationship("Customer", back_populates="service_orders")
    vehicle = relationship("Vehicle", back_populates="service_orders")
    technician = relationship("Technician", back_populates="service_orders")
    service_items = relationship(
        "ServiceItem", back_populates="service_order", cascade="all, delete-orphan"
    )
    order_parts = relationship(
        "OrderPart", back_populates="service_order", cascade="all, delete-orphan"
    )
    invoice = relationship("Invoice", back_populates="service_order", uselist=False)

    def calculate_totals(self) -> Decimal:
        """Recompute labour, parts and grand totals from the line items."""
        self.labor_total = sum((money(i.labor_cost) for i in self.service_items), ZERO)
        self.parts_total = sum((money(p.total_price) for p in self.order_parts), ZERO)
        self.total_amount = self.labor_total + self.parts_total
        return self.total_amount

    def __repr__(self):
        return f"<ServiceOrder {self.order_number} {self.status}>"


class ServiceItem(Base):
    """One labour line on a work order."""

    __tablename__ = "service_items"

    id = Column(Integer, primary_key=True)
    service_order_id = Column(
        Integer, ForeignKey("service_orders.id", ondelete="CASCADE"), nullable=False
    )
    service_type_id = Column(Integer, ForeignKey("service_types.id"))
    description = Column(Text)
    labor_hours = Column(DECIMAL(5, 2))
    labor_rate = Column(DECIMAL(10, 2))
    labor_cost = Column(DECIMAL(10, 2))
    gst_rate = Column(DECIMAL(5, 4), default=Decimal("0.18"), server_default="0.18", nullable=False)
    status = Column(String(20), default="pending")

    service_order = relationship("ServiceOrder", back_populates="service_items")
    service_type = relationship("ServiceType", back_populates="service_items")


class OrderPart(Base):
    """A part used on a work order, with the price at the time it was added."""

    __tablename__ = "order_parts"

    id = Column(Integer, primary_key=True)
    service_order_id = Column(
        Integer, ForeignKey("service_orders.id", ondelete="CASCADE"), nullable=False
    )
    part_id = Column(Integer, ForeignKey("parts.id"), nullable=False)
    quantity = Column(Integer, nullable=False)
    unit_price = Column(DECIMAL(10, 2), nullable=False)
    total_price = Column(DECIMAL(10, 2), nullable=False)
    gst_rate = Column(DECIMAL(5, 4), default=Decimal("0.18"), server_default="0.18", nullable=False)

    service_order = relationship("ServiceOrder", back_populates="order_parts")
    part = relationship("Part", back_populates="order_parts")


class Invoice(Base):
    __tablename__ = "invoices"

    id = Column(Integer, primary_key=True)
    invoice_number = Column(String(30), unique=True, nullable=False)
    service_order_id = Column(Integer, ForeignKey("service_orders.id"))
    customer_id = Column(Integer, ForeignKey("customers.id"))
    subtotal = Column(DECIMAL(12, 2), nullable=False)
    # GST: CGST + SGST inside the shop's state, IGST across states (see services/gst.py).
    cgst_amount = Column(DECIMAL(12, 2), default=0)
    sgst_amount = Column(DECIMAL(12, 2), default=0)
    igst_amount = Column(DECIMAL(12, 2), default=0)
    tax_amount = Column(DECIMAL(12, 2), default=0)  # total GST
    place_of_supply = Column(String(2))  # GST state code, e.g. "24" (Gujarat)
    customer_gstin = Column(String(15))  # snapshot at invoicing time
    discount_amount = Column(DECIMAL(12, 2), default=0)
    total_amount = Column(DECIMAL(12, 2), nullable=False)
    status = Column(String(20), default=InvoiceStatus.UNPAID, nullable=False)
    notes = Column(Text)
    created_at = Column(DateTime, default=utcnow)
    due_date = Column(Date)

    service_order = relationship("ServiceOrder", back_populates="invoice")
    customer = relationship("Customer", back_populates="invoices")
    payments = relationship("Payment", back_populates="invoice", cascade="all, delete-orphan")

    @property
    def amount_paid(self) -> Decimal:
        return sum((money(p.amount) for p in self.payments), ZERO)

    @property
    def balance_due(self) -> Decimal:
        """What the customer still owes (never negative)."""
        return max(money(self.total_amount) - self.amount_paid, ZERO)

    @property
    def overpaid_amount(self) -> Decimal:
        """Money paid beyond the total (e.g. a tip)."""
        return max(self.amount_paid - money(self.total_amount), ZERO)

    def update_status(self) -> None:
        """Derive unpaid/partial/paid from payments. Call after any payment or total change."""
        if self.status == InvoiceStatus.CANCELLED:
            return
        if self.balance_due == ZERO:
            self.status = InvoiceStatus.PAID
        elif self.amount_paid > ZERO:
            self.status = InvoiceStatus.PARTIAL
        else:
            self.status = InvoiceStatus.UNPAID

    def __repr__(self):
        return f"<Invoice {self.invoice_number} {self.status}>"


class Payment(Base):
    __tablename__ = "payments"

    id = Column(Integer, primary_key=True)
    invoice_id = Column(Integer, ForeignKey("invoices.id"), nullable=False)
    amount = Column(DECIMAL(12, 2), nullable=False)
    payment_method = Column(String(20), nullable=False)
    reference = Column(String(100))
    notes = Column(Text)
    paid_at = Column(DateTime, default=utcnow)
    received_by = Column(Integer, ForeignKey("users.id"))

    invoice = relationship("Invoice", back_populates="payments")
    receiver = relationship("User", back_populates="payments_received")


class AuditLog(Base):
    """Who changed what, and when. Written automatically by database/audit.py."""

    __tablename__ = "audit_log"

    id = Column(Integer, primary_key=True)
    at = Column(DateTime, default=utcnow, nullable=False, index=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"))
    action = Column(String(20), nullable=False)  # create | update | delete | login | login_failed
    entity = Column(String(50), nullable=False, index=True)  # table name, e.g. "service_orders"
    entity_id = Column(Integer)
    label = Column(String(200))  # human-readable, e.g. "WO-20261128-0001"
    changes = Column(Text)  # JSON {"field": [old, new]} for updates

    user = relationship("User")

    def __repr__(self):
        return f"<AuditLog {self.action} {self.entity}#{self.entity_id}>"


class ReminderChannel(StrEnum):
    WHATSAPP = "whatsapp"
    CALL = "call"
    SMS = "sms"


class ServiceReminder(Base):
    """A service reminder sent to a customer (who sent it, how, and any note)."""

    __tablename__ = "service_reminders"

    id = Column(Integer, primary_key=True)
    vehicle_id = Column(Integer, ForeignKey("vehicles.id", ondelete="CASCADE"), nullable=False)
    sent_at = Column(DateTime, default=utcnow, nullable=False)
    sent_by = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"))
    channel = Column(String(20), nullable=False)
    due_date = Column(Date)  # the service date this reminder was about
    note = Column(Text)

    vehicle = relationship("Vehicle", back_populates="reminders")
    sender = relationship("User")


class CustomerActivity(Base):
    """A note or a follow-up task on a customer (the CRM part of the customer timeline)."""

    __tablename__ = "customer_activities"

    id = Column(Integer, primary_key=True)
    customer_id = Column(Integer, ForeignKey("customers.id", ondelete="CASCADE"), nullable=False)
    kind = Column(String(10), nullable=False)  # "note" | "task"
    text = Column(Text, nullable=False)
    due_date = Column(Date)  # tasks only
    done_at = Column(DateTime)  # tasks only
    author_id = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"))
    created_at = Column(DateTime, default=utcnow, nullable=False)

    customer = relationship("Customer", back_populates="activities")
    author = relationship("User")


class PurchaseOrderStatus(StrEnum):
    ORDERED = "ordered"
    RECEIVED = "received"
    CANCELLED = "cancelled"


class PurchaseOrder(Base):
    """Parts ordered from a supplier. Receiving it adds the quantities to stock."""

    __tablename__ = "purchase_orders"

    id = Column(Integer, primary_key=True)
    po_number = Column(String(30), unique=True, nullable=False)
    supplier = Column(String(100), nullable=False)
    status = Column(String(20), default=PurchaseOrderStatus.ORDERED, nullable=False)
    notes = Column(Text)
    created_by = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"))
    created_at = Column(DateTime, default=utcnow, nullable=False)
    received_at = Column(DateTime)

    lines = relationship(
        "PurchaseOrderLine", back_populates="purchase_order", cascade="all, delete-orphan"
    )

    @property
    def total(self) -> Decimal:
        return sum((money(line.unit_cost) * line.quantity for line in self.lines), ZERO)


class PurchaseOrderLine(Base):
    __tablename__ = "purchase_order_lines"

    id = Column(Integer, primary_key=True)
    purchase_order_id = Column(
        Integer, ForeignKey("purchase_orders.id", ondelete="CASCADE"), nullable=False
    )
    part_id = Column(Integer, ForeignKey("parts.id"), nullable=False)
    quantity = Column(Integer, nullable=False)
    unit_cost = Column(DECIMAL(10, 2))

    purchase_order = relationship("PurchaseOrder", back_populates="lines")
    part = relationship("Part")
