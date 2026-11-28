"""Human-readable document numbers: WO-20261128-0001, INV/26-27/0001, PO/26-27/0001, BRK-004."""

import re
from datetime import date

from sqlalchemy import func, select
from sqlalchemy.orm import InstrumentedAttribute, Session

import config
from database.models import Part
from services.gst import financial_year


def daily_stem(prefix: str) -> str:
    return f"{prefix}-{date.today():%Y%m%d}-"


def fy_stem(prefix: str) -> str:
    """GST invoices need one consecutive series per financial year, max 16 characters."""
    return f"{prefix}/{financial_year()}/"


def next_document_number(db: Session, column: InstrumentedAttribute, stem: str) -> str:
    """Next number in the series that starts with `stem`, e.g. WO-20261128-0007.

    The column has a UNIQUE constraint, so two simultaneous requests can never both
    save the same number; callers retry on IntegrityError.
    """
    last = db.scalar(select(func.max(column)).where(column.like(f"{stem}%")))
    sequence = int(last[len(stem) :]) + 1 if last else 1
    return f"{stem}{sequence:04d}"


def next_sku(db: Session, category: str | None) -> str:
    """Next SKU for a category, e.g. "Brakes" -> BRK-004. Unknown categories use PRT."""
    prefix = config.app_config.CATEGORY_CODE_MAP.get(category or "", "PRT")
    skus = db.scalars(select(Part.sku).where(Part.sku.like(f"{prefix}-%")))
    numbers = [int(m.group(1)) for s in skus if (m := re.fullmatch(rf"{prefix}-(\d+)", s))]
    return f"{prefix}-{max(numbers, default=0) + 1:03d}"
