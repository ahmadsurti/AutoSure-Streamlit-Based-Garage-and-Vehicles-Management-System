"""Reading the audit trail (writing happens automatically in database/audit.py)."""

import json
from datetime import timedelta

from sqlalchemy import or_
from sqlalchemy.orm import Session

from database.models import AuditLog, utcnow


class AuditService:
    def __init__(self, db: Session):
        self.db = db

    def search(
        self,
        days: int = 30,
        entity: str | None = None,
        action: str | None = None,
        user_id: int | None = None,
        text: str | None = None,
        limit: int = 500,
    ) -> list[AuditLog]:
        query = self.db.query(AuditLog).filter(AuditLog.at >= utcnow() - timedelta(days=days))
        if entity:
            query = query.filter(AuditLog.entity == entity)
        if action:
            query = query.filter(AuditLog.action == action)
        if user_id:
            query = query.filter(AuditLog.user_id == user_id)
        if text:
            term = f"%{text.strip()}%"
            query = query.filter(or_(AuditLog.label.ilike(term), AuditLog.changes.ilike(term)))
        return query.order_by(AuditLog.at.desc(), AuditLog.id.desc()).limit(limit).all()

    def history(self, entity: str, entity_id: int) -> list[AuditLog]:
        """Everything that happened to one record, newest first."""
        return (
            self.db.query(AuditLog)
            .filter(AuditLog.entity == entity, AuditLog.entity_id == entity_id)
            .order_by(AuditLog.at.desc(), AuditLog.id.desc())
            .all()
        )

    def entities(self) -> list[str]:
        return sorted(e for (e,) in self.db.query(AuditLog.entity).distinct())


def describe_changes(entry: AuditLog) -> str:
    """'status: pending → in_progress; diagnosis: — → Worn pads'."""
    if not entry.changes:
        return ""
    return "; ".join(
        f"{field}: {old if old not in (None, '') else '—'} → {new if new not in (None, '') else '—'}"
        for field, (old, new) in json.loads(entry.changes).items()
    )
