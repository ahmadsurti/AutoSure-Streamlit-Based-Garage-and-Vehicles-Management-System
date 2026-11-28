"""Technician lookups."""

from sqlalchemy.orm import Session

from database.models import Technician


class TechnicianService:
    def __init__(self, db: Session):
        self.db = db

    def get_active(self) -> list[Technician]:
        return (
            self.db.query(Technician)
            .filter(Technician.is_active.is_(True))
            .order_by(Technician.name)
            .all()
        )
