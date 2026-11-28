"""Automatic audit trail.

Every insert, update and delete of the models below is recorded in `audit_log` by one
SQLAlchemy hook, so no service has to remember to log anything. The acting user comes
from `set_actor()`, which the page guard calls on every page run.
"""

import json
from contextvars import ContextVar
from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import event, insert, inspect
from sqlalchemy.orm import Session

from database.models import (
    AuditLog,
    Customer,
    Invoice,
    OrderPart,
    Part,
    Payment,
    ServiceItem,
    ServiceOrder,
    ServiceType,
    Technician,
    User,
    Vehicle,
    utcnow,
)

AUDITED = (
    Customer,
    Invoice,
    OrderPart,
    Part,
    Payment,
    ServiceItem,
    ServiceOrder,
    ServiceType,
    Technician,
    User,
    Vehicle,
)
IGNORED_FIELDS = {"created_at", "updated_at", "last_login"}  # noise, not decisions
REDACTED_FIELDS = {"password_hash"}
_LABEL_FIELDS = ("order_number", "invoice_number", "sku", "license_plate", "username", "name")

_actor: ContextVar[int | None] = ContextVar("audit_actor", default=None)


def set_actor(user_id: int | None) -> None:
    """Attribute changes made during this page run to `user_id`."""
    _actor.set(user_id)


def label_for(obj) -> str:
    for field in _LABEL_FIELDS:
        if value := getattr(obj, field, None):
            return str(value)[:200]
    return f"{type(obj).__name__} #{obj.id}"


def record(db: Session, action: str, entity: str, label: str, entity_id: int | None = None) -> None:
    """Log an event that isn't a row change (e.g. a login)."""
    db.add(
        AuditLog(
            user_id=_actor.get(), action=action, entity=entity, entity_id=entity_id, label=label
        )
    )


def _jsonable(value):
    if isinstance(value, Decimal | date | datetime):
        return str(value)
    return value


def _changes(obj) -> dict:
    """{field: [old, new]} for columns modified on `obj` in this flush."""
    out = {}
    state = inspect(obj)
    for attr in state.mapper.column_attrs:
        if attr.key in IGNORED_FIELDS:
            continue
        history = state.attrs[attr.key].history
        if not history.has_changes():
            continue
        old = history.deleted[0] if history.deleted else None
        new = history.added[0] if history.added else None
        if attr.key in REDACTED_FIELDS:
            old, new = "***", "*** (changed)"
        if old != new:
            out[attr.key] = [_jsonable(old), _jsonable(new)]
    return out


@event.listens_for(Session, "after_flush")
def _audit_flush(session: Session, _flush_context) -> None:
    rows = []
    groups = (("create", session.new), ("update", session.dirty), ("delete", session.deleted))
    for action, objects in groups:
        for obj in objects:
            if not isinstance(obj, AUDITED):
                continue
            changes = None
            if action == "update":
                changes = _changes(obj)
                if not changes:
                    continue  # only ignored fields changed
            rows.append(
                {
                    "at": utcnow(),
                    "user_id": _actor.get(),
                    "action": action,
                    "entity": obj.__tablename__,
                    "entity_id": obj.id,
                    "label": label_for(obj),
                    "changes": json.dumps(changes, ensure_ascii=False) if changes else None,
                }
            )
    if rows:
        # Written on the same connection, inside the same transaction as the change itself.
        session.connection().execute(insert(AuditLog), rows)
