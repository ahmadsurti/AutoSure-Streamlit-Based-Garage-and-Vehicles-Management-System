"""Vehicles."""

from sqlalchemy import or_
from sqlalchemy.orm import Session

from database.models import Vehicle
from utils.validators import normalize_plate, validate_license_plate, validate_vin, validate_year

_EDITABLE = (
    "customer_id",
    "make",
    "model",
    "year",
    "vin",
    "license_plate",
    "color",
    "current_mileage",
    "notes",
)


class VehicleService:
    def __init__(self, db: Session):
        self.db = db

    # ── Queries ──────────────────────────────────────────────────────────────

    def get_all(self, skip: int = 0, limit: int = 100) -> list[Vehicle]:
        return (
            self.db.query(Vehicle)
            .order_by(Vehicle.created_at.desc())
            .offset(skip)
            .limit(limit)
            .all()
        )

    def get_by_id(self, vehicle_id: int) -> Vehicle | None:
        return self.db.get(Vehicle, vehicle_id)

    def get_by_customer(self, customer_id: int) -> list[Vehicle]:
        return (
            self.db.query(Vehicle)
            .filter(Vehicle.customer_id == customer_id)
            .order_by(Vehicle.created_at.desc())
            .all()
        )

    def search(self, query: str) -> list[Vehicle]:
        term = f"%{query.strip()}%"
        plate_term = f"%{normalize_plate(query)}%"
        return (
            self.db.query(Vehicle)
            .filter(
                or_(
                    Vehicle.license_plate.ilike(plate_term),
                    Vehicle.vin.ilike(term),
                    Vehicle.make.ilike(term),
                    Vehicle.model.ilike(term),
                )
            )
            .all()
        )

    def get_by_license_plate(self, plate: str) -> Vehicle | None:
        return (
            self.db.query(Vehicle).filter(Vehicle.license_plate == normalize_plate(plate)).first()
        )

    def get_by_vin(self, vin: str) -> Vehicle | None:
        return self.db.query(Vehicle).filter(Vehicle.vin == vin.strip().upper()).first()

    def get_service_history(self, vehicle_id: int) -> list:
        vehicle = self.get_by_id(vehicle_id)
        return vehicle.service_orders if vehicle else []

    def get_count(self) -> int:
        return self.db.query(Vehicle).count()

    # ── Commands ─────────────────────────────────────────────────────────────

    def create(
        self,
        customer_id: int,
        make: str,
        model: str,
        year: int | None = None,
        vin: str | None = None,
        license_plate: str | None = None,
        color: str | None = None,
        current_mileage: int | None = None,
        notes: str | None = None,
    ) -> tuple[Vehicle | None, str]:
        data, error = self._clean(
            {
                "customer_id": customer_id,
                "make": make,
                "model": model,
                "year": year,
                "vin": vin,
                "license_plate": license_plate,
                "color": color,
                "current_mileage": current_mileage,
                "notes": notes,
            }
        )
        if error:
            return None, error
        vehicle = Vehicle(**data)
        self.db.add(vehicle)
        self.db.commit()
        return vehicle, f"{vehicle.display_name} added"

    def update(self, vehicle_id: int, **changes) -> tuple[Vehicle | None, str]:
        vehicle = self.get_by_id(vehicle_id)
        if not vehicle:
            return None, "Vehicle not found"
        current = {field: getattr(vehicle, field) for field in _EDITABLE}
        current.update({k: v for k, v in changes.items() if k in _EDITABLE})
        data, error = self._clean(current, exclude_id=vehicle_id)
        if error:
            return None, error
        if vehicle.current_mileage and (data["current_mileage"] or 0) < vehicle.current_mileage:
            return None, "Mileage cannot go down"
        for field, value in data.items():
            setattr(vehicle, field, value)
        self.db.commit()
        return vehicle, "Vehicle updated"

    def delete(self, vehicle_id: int) -> tuple[bool, str]:
        vehicle = self.get_by_id(vehicle_id)
        if not vehicle:
            return False, "Vehicle not found"
        if vehicle.service_orders:
            return False, "Cannot delete a vehicle with service history"
        self.db.delete(vehicle)
        self.db.commit()
        return True, "Vehicle deleted"

    def _clean(self, data: dict, exclude_id: int | None = None) -> tuple[dict, str | None]:
        """Normalise and validate; checks VIN and plate are not already registered."""
        data = {k: (v.strip() or None) if isinstance(v, str) else v for k, v in data.items()}
        if not data.get("make") or not data.get("model"):
            return data, "Make and model are required"
        for field in ("make", "model", "color"):
            if data.get(field):
                data[field] = data[field].title()
        if data.get("vin"):
            data["vin"] = data["vin"].upper()
        if data.get("license_plate"):
            data["license_plate"] = normalize_plate(data["license_plate"])
        if data.get("current_mileage") is not None and data["current_mileage"] < 0:
            return data, "Mileage cannot be negative"

        for ok, msg in (
            validate_year(data.get("year")),
            validate_vin(data.get("vin")),
            validate_license_plate(data.get("license_plate")),
        ):
            if not ok:
                return data, msg

        for field, label in (("vin", "VIN"), ("license_plate", "license plate")):
            if data.get(field):
                duplicate = self.db.query(Vehicle).filter(getattr(Vehicle, field) == data[field])
                if exclude_id:
                    duplicate = duplicate.filter(Vehicle.id != exclude_id)
                if duplicate.first():
                    return data, f"A vehicle with this {label} is already registered"
        return data, None
