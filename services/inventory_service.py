"""Parts inventory and purchase orders to suppliers."""

from decimal import Decimal, InvalidOperation

from sqlalchemy import or_, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

import config
from database.models import (
    ZERO,
    Part,
    PurchaseOrder,
    PurchaseOrderLine,
    PurchaseOrderStatus,
    money,
    utcnow,
)
from services.numbering import fy_stem, next_document_number, next_sku

GST_RATES = [Decimal(r) for r in ("0", "0.05", "0.12", "0.18", "0.28")]  # the GST slabs

_EDITABLE = (
    "name",
    "category",
    "description",
    "cost_price",
    "selling_price",
    "reorder_level",
    "location",
    "supplier",
    "hsn_code",
    "gst_rate",
    "is_active",
)


class InventoryService:
    def __init__(self, db: Session):
        self.db = db

    # ── Queries ──────────────────────────────────────────────────────────────

    def _active(self):
        return self.db.query(Part).filter(Part.is_active.is_(True))

    def get_all(self, skip: int = 0, limit: int = 100, active_only: bool = True) -> list[Part]:
        query = self._active() if active_only else self.db.query(Part)
        return query.order_by(Part.name).offset(skip).limit(limit).all()

    def get_by_id(self, part_id: int) -> Part | None:
        return self.db.get(Part, part_id)

    def get_by_sku(self, sku: str) -> Part | None:
        return self.db.query(Part).filter(Part.sku == sku.strip().upper()).first()

    def search(self, query: str) -> list[Part]:
        term = f"%{query.strip()}%"
        return (
            self._active()
            .filter(or_(Part.sku.ilike(term), Part.name.ilike(term), Part.category.ilike(term)))
            .order_by(Part.name)
            .all()
        )

    def get_by_category(self, category: str) -> list[Part]:
        return self._active().filter(Part.category == category).order_by(Part.name).all()

    def get_categories(self) -> list[str]:
        return sorted(c for (c,) in self.db.query(Part.category).distinct() if c)

    def get_low_stock(self) -> list[Part]:
        """Parts at or below their reorder level."""
        return (
            self._active()
            .filter(Part.stock_quantity <= Part.reorder_level)
            .order_by(Part.stock_quantity)
            .all()
        )

    def get_out_of_stock(self) -> list[Part]:
        return self._active().filter(Part.stock_quantity <= 0).order_by(Part.name).all()

    def get_inventory_value(self) -> dict:
        parts = self._active().all()
        cost = sum((money(p.cost_price) * p.stock_quantity for p in parts), ZERO)
        retail = sum((money(p.selling_price) * p.stock_quantity for p in parts), ZERO)
        return {
            "total_parts": len(parts),
            "total_units": sum(p.stock_quantity for p in parts),
            "cost_value": cost,
            "retail_value": retail,
            "potential_profit": retail - cost,
        }

    def get_count(self, active_only: bool = True) -> int:
        return (self._active() if active_only else self.db.query(Part)).count()

    def suggest_sku(self, category: str | None) -> str:
        return next_sku(self.db, category)

    # ── Commands ─────────────────────────────────────────────────────────────

    def create(
        self,
        name: str,
        selling_price,
        sku: str | None = None,
        category: str | None = None,
        description: str | None = None,
        cost_price=None,
        stock_quantity: int = 0,
        reorder_level: int | None = None,
        location: str | None = None,
        supplier: str | None = None,
        hsn_code: str | None = None,
        gst_rate=None,
    ) -> tuple[Part | None, str]:
        """Create a part. Leave `sku` empty to generate one from the category."""
        if stock_quantity < 0:
            return None, "Opening stock cannot be negative"
        data, error = _clean(
            {
                "name": name,
                "category": category,
                "description": description,
                "cost_price": cost_price,
                "selling_price": selling_price,
                "reorder_level": (
                    config.app_config.DEFAULT_REORDER_LEVEL
                    if reorder_level is None
                    else reorder_level
                ),
                "location": location,
                "supplier": supplier,
                "hsn_code": hsn_code,
                "gst_rate": config.app_config.TAX_RATE if gst_rate is None else gst_rate,
            }
        )
        if error:
            return None, error
        sku = (sku or "").strip().upper() or next_sku(self.db, data["category"])
        if self.get_by_sku(sku):
            return None, f"A part with SKU {sku} already exists"
        part = Part(sku=sku, stock_quantity=stock_quantity, is_active=True, **data)
        self.db.add(part)
        self.db.commit()
        return part, f"Part {sku} created"

    def update(self, part_id: int, **changes) -> tuple[Part | None, str]:
        """Edit part details. Stock changes go through adjust_stock() so they are explicit."""
        part = self.get_by_id(part_id)
        if not part:
            return None, "Part not found"
        current = {field: getattr(part, field) for field in _EDITABLE}
        current.update({k: v for k, v in changes.items() if k in _EDITABLE})
        data, error = _clean(current)
        if error:
            return None, error
        for field, value in data.items():
            setattr(part, field, value)
        self.db.commit()
        return part, "Part updated"

    def adjust_stock(self, part_id: int, quantity: int, reason: str | None = None):
        """Add (positive) or remove (negative) stock, e.g. for deliveries or write-offs."""
        part = self.get_by_id(part_id)
        if not part:
            return None, "Part not found"
        if quantity == 0:
            return None, "Adjustment cannot be zero"
        if part.stock_quantity + quantity < 0:
            return None, f"Only {part.stock_quantity} in stock"
        part.stock_quantity += quantity
        self.db.commit()
        verb = "added" if quantity > 0 else "removed"
        return part, f"{abs(quantity)} units {verb}" + (f" ({reason})" if reason else "")

    def delete(self, part_id: int) -> tuple[bool, str]:
        """Delete an unused part; parts with order history are deactivated instead."""
        part = self.get_by_id(part_id)
        if not part:
            return False, "Part not found"
        if part.order_parts:
            part.is_active = False
            self.db.commit()
            return True, "Part deactivated (it appears on past work orders)"
        self.db.delete(part)
        self.db.commit()
        return True, "Part deleted"

    # ── Purchase orders ──────────────────────────────────────────────────────

    def purchase_orders(self, status: str | None = None) -> list[PurchaseOrder]:
        query = self.db.query(PurchaseOrder)
        if status:
            query = query.filter(PurchaseOrder.status == status)
        return query.order_by(PurchaseOrder.created_at.desc()).all()

    def reorder_suggestions(self) -> dict[str, list[tuple[Part, int]]]:
        """Low-stock parts grouped by supplier, with a quantity that refills to 2x reorder level.

        ponytail: "2x reorder level" is a rule of thumb; per-part order quantities can come later.
        """
        suggestions: dict[str, list[tuple[Part, int]]] = {}
        for part in self.get_low_stock():
            quantity = max(part.reorder_level * 2 - part.stock_quantity, 1)
            suggestions.setdefault(part.supplier or "Unknown supplier", []).append((part, quantity))
        return suggestions

    def create_purchase_order(
        self,
        supplier: str,
        lines: list[tuple[int, int]],
        created_by: int | None,
        notes: str | None = None,
    ) -> tuple[PurchaseOrder | None, str]:
        """lines = [(part_id, quantity), ...]. Unit costs are taken from each part's cost price."""
        supplier = (supplier or "").strip()
        lines = [(pid, qty) for pid, qty in lines if qty]
        if not supplier:
            return None, "Supplier is required"
        if not lines or any(qty < 1 for _, qty in lines):
            return None, "Add at least one part with a quantity of 1 or more"
        parts = {
            p.id: p for p in self.db.query(Part).filter(Part.id.in_([pid for pid, _ in lines]))
        }
        if len(parts) != len({pid for pid, _ in lines}):
            return None, "One of the parts no longer exists"
        for _ in range(3):
            po = PurchaseOrder(
                po_number=next_document_number(
                    self.db, PurchaseOrder.po_number, fy_stem(config.app_config.PO_PREFIX)
                ),
                supplier=supplier,
                created_by=created_by,
                notes=(notes or "").strip() or None,
                lines=[
                    PurchaseOrderLine(part_id=pid, quantity=qty, unit_cost=parts[pid].cost_price)
                    for pid, qty in lines
                ],
            )
            self.db.add(po)
            try:
                self.db.commit()
                return po, f"Purchase order {po.po_number} created"
            except IntegrityError:  # number taken a moment ago; try the next one
                self.db.rollback()
        return None, "Could not allocate a PO number. Please try again."

    def receive_purchase_order(self, po_id: int) -> tuple[PurchaseOrder | None, str]:
        """The delivery arrived: add every line to stock and refresh the parts' cost prices."""
        po = self.db.get(PurchaseOrder, po_id)
        if not po:
            return None, "Purchase order not found"
        if po.status != PurchaseOrderStatus.ORDERED:
            return None, f"This purchase order is already {po.status}"
        for line in po.lines:
            self.db.execute(
                update(Part)
                .where(Part.id == line.part_id)
                .values(stock_quantity=Part.stock_quantity + line.quantity)
            )
            if line.unit_cost is not None:
                line.part.cost_price = line.unit_cost
        po.status, po.received_at = PurchaseOrderStatus.RECEIVED, utcnow()
        self.db.commit()
        return (
            po,
            f"{po.po_number} received: {sum(line.quantity for line in po.lines)} units added to stock",
        )

    def cancel_purchase_order(self, po_id: int) -> tuple[bool, str]:
        po = self.db.get(PurchaseOrder, po_id)
        if not po:
            return False, "Purchase order not found"
        if po.status != PurchaseOrderStatus.ORDERED:
            return False, f"This purchase order is already {po.status}"
        po.status = PurchaseOrderStatus.CANCELLED
        self.db.commit()
        return True, f"{po.po_number} cancelled"

    @staticmethod
    def purchase_order_text(po: PurchaseOrder) -> str:
        """Plain text to send to the supplier (WhatsApp, email or print)."""
        cfg = config.app_config
        lines = [f"- {line.part.name} ({line.part.sku}) x {line.quantity}" for line in po.lines]
        return "\n".join(
            [
                f"Purchase order {po.po_number} from {cfg.COMPANY_NAME} ({cfg.COMPANY_PHONE})",
                f"To: {po.supplier}",
                *lines,
                "Please confirm the delivery date. Thank you!",
            ]
        )


def _clean(data: dict) -> tuple[dict, str | None]:
    data = {k: (v.strip() or None) if isinstance(v, str) else v for k, v in data.items()}
    if not data.get("name"):
        return data, "Part name is required"
    try:
        for field in ("selling_price", "cost_price"):
            if data.get(field) is not None:
                data[field] = money(Decimal(str(data[field])))
    except InvalidOperation:
        return data, "Prices must be numbers"
    if data.get("selling_price") is None or data["selling_price"] < 0:
        return data, "A valid selling price is required"
    if data.get("cost_price") is not None and data["cost_price"] < 0:
        return data, "Cost price cannot be negative"
    if data.get("reorder_level") is not None and data["reorder_level"] < 0:
        return data, "Reorder level cannot be negative"
    if "gst_rate" in data:
        data["gst_rate"] = Decimal(str(data["gst_rate"]))
        if data["gst_rate"] not in GST_RATES:
            return data, "GST rate must be one of 0%, 5%, 12%, 18% or 28%"
    return data, None
