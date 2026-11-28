"""Service reminders: when each vehicle is next due, who to contact, and what was sent.

The schedule is set automatically when a work order is completed (see
ServiceOrderService.update_status): next service = today + SERVICE_INTERVAL_MONTHS,
or odometer + SERVICE_INTERVAL_KM, whichever comes first.
"""

import calendar
import re
from dataclasses import dataclass
from datetime import date, timedelta
from urllib.parse import quote

from sqlalchemy import or_
from sqlalchemy.orm import Session

import config
from database.models import CustomerType, ReminderChannel, ServiceReminder, Vehicle


def add_months(day: date, months: int) -> date:
    """date + N months, clamped to the month's last day (31 Jan + 1 month = 28/29 Feb)."""
    month_index = day.month - 1 + months
    year, month = day.year + month_index // 12, month_index % 12 + 1
    return date(year, month, min(day.day, calendar.monthrange(year, month)[1]))


def whatsapp_number(phone: str | None) -> str | None:
    """Indian phone -> WhatsApp format (91XXXXXXXXXX), or None if it can't be a mobile number."""
    digits = re.sub(r"\D", "", phone or "")
    if len(digits) == 11 and digits.startswith("0"):
        digits = digits[1:]
    if len(digits) == 10:
        digits = "91" + digits
    return digits if len(digits) == 12 and digits.startswith("91") else None


def _greeting_name(customer) -> str:
    """First name for people ("Priya"), the full name for businesses ("Gujarat Auto Parts Ltd")."""
    if not customer:
        return "there"
    if customer.customer_type == CustomerType.WHOLESALE:
        return customer.name
    return customer.name.split()[0]


@dataclass
class DueVehicle:
    vehicle: Vehicle
    due_date: date | None
    days_left: int | None  # negative = overdue
    km_due: bool  # odometer already past next_service_km
    last_reminder: ServiceReminder | None

    @property
    def overdue(self) -> bool:
        return self.km_due or (self.days_left is not None and self.days_left < 0)


class ReminderService:
    def __init__(self, db: Session):
        self.db = db

    # ── Scheduling ───────────────────────────────────────────────────────────

    @staticmethod
    def schedule_next_service(vehicle: Vehicle, odometer_km: int | None, today: date | None = None):
        """Record a completed service and plan the next one (caller commits)."""
        cfg = config.app_config
        today = today or date.today()
        vehicle.last_service_date = today
        vehicle.next_service_date = add_months(today, cfg.SERVICE_INTERVAL_MONTHS)
        reading = odometer_km or vehicle.current_mileage
        vehicle.next_service_km = reading + cfg.SERVICE_INTERVAL_KM if reading else None
        vehicle.remind_after = None  # a new schedule clears any snooze

    def set_schedule(
        self, vehicle_id: int, next_date: date | None, next_km: int | None
    ) -> tuple[Vehicle | None, str]:
        """Manually override when a vehicle is next due."""
        vehicle = self.db.get(Vehicle, vehicle_id)
        if not vehicle:
            return None, "Vehicle not found"
        if next_km is not None and next_km < (vehicle.current_mileage or 0):
            return None, "Next service km can't be below the current odometer reading"
        vehicle.next_service_date, vehicle.next_service_km = next_date, next_km
        vehicle.remind_after = None
        self.db.commit()
        return vehicle, "Service schedule updated"

    # ── Who is due ───────────────────────────────────────────────────────────

    def due(self, within_days: int | None = None, today: date | None = None) -> list[DueVehicle]:
        """Vehicles due within `within_days` (or already overdue), most urgent first.

        Skips vehicles whose owner opted out, that are snoozed, or that have no owner.
        """
        today = today or date.today()
        horizon = today + timedelta(
            days=config.app_config.REMINDER_WINDOW_DAYS if within_days is None else within_days
        )
        candidates = (
            self.db.query(Vehicle)
            .filter(
                Vehicle.customer_id.isnot(None),
                Vehicle.reminders_opt_out.is_(False),
                or_(Vehicle.remind_after.is_(None), Vehicle.remind_after <= today),
                or_(
                    Vehicle.next_service_date <= horizon,
                    Vehicle.next_service_km <= Vehicle.current_mileage,
                ),
            )
            .all()
        )
        items = [
            DueVehicle(
                vehicle=v,
                due_date=v.next_service_date,
                days_left=(v.next_service_date - today).days if v.next_service_date else None,
                km_due=bool(
                    v.next_service_km
                    and v.current_mileage
                    and v.current_mileage >= v.next_service_km
                ),
                last_reminder=v.reminders[0] if v.reminders else None,
            )
            for v in candidates
        ]
        return sorted(
            items, key=lambda d: (not d.km_due, d.days_left if d.days_left is not None else 0)
        )

    def count_due(self) -> int:
        return len(self.due())

    # ── Contacting the customer ──────────────────────────────────────────────

    @staticmethod
    def message(vehicle: Vehicle) -> str:
        cfg = config.app_config
        owner = _greeting_name(vehicle.customer)
        plate = f" ({vehicle.license_plate})" if vehicle.license_plate else ""
        when = (
            f"on {vehicle.next_service_date:%d %b %Y}"
            if vehicle.next_service_date and vehicle.next_service_date >= date.today()
            else "now"
        )
        return (
            f"Namaste {owner}! This is {cfg.COMPANY_NAME}. Your {vehicle.display_name}{plate} "
            f"is due for its service {when}. Reply here or call {cfg.COMPANY_PHONE} to book a slot. "
            "Thank you!"
        )

    def whatsapp_link(self, vehicle: Vehicle, text: str | None = None) -> str | None:
        """A wa.me link that opens WhatsApp with the message typed in (no API, no cost).

        None when the customer has no usable mobile number.
        """
        number = whatsapp_number(vehicle.customer.phone if vehicle.customer else None)
        return (
            f"https://wa.me/{number}?text={quote(text or self.message(vehicle))}"
            if number
            else None
        )

    def log_sent(
        self, vehicle_id: int, channel: str, sent_by: int | None, note: str | None = None
    ) -> tuple[ServiceReminder | None, str]:
        vehicle = self.db.get(Vehicle, vehicle_id)
        if not vehicle:
            return None, "Vehicle not found"
        if channel not in set(ReminderChannel):
            return None, f"Channel must be one of: {', '.join(ReminderChannel)}"
        reminder = ServiceReminder(
            vehicle_id=vehicle.id,
            channel=channel,
            sent_by=sent_by,
            due_date=vehicle.next_service_date,
            note=(note or "").strip() or None,
        )
        self.db.add(reminder)
        # Don't show it again for a few days while the customer replies.
        vehicle.remind_after = date.today() + timedelta(days=3)
        self.db.commit()
        return reminder, f"Reminder logged for {vehicle.display_name}"

    def snooze(self, vehicle_id: int, days: int) -> tuple[Vehicle | None, str]:
        vehicle = self.db.get(Vehicle, vehicle_id)
        if not vehicle:
            return None, "Vehicle not found"
        if days < 1:
            return None, "Snooze for at least one day"
        vehicle.remind_after = date.today() + timedelta(days=days)
        self.db.commit()
        return vehicle, f"Snoozed until {vehicle.remind_after:%d %b}"

    def set_opt_out(self, vehicle_id: int, opt_out: bool) -> tuple[Vehicle | None, str]:
        vehicle = self.db.get(Vehicle, vehicle_id)
        if not vehicle:
            return None, "Vehicle not found"
        vehicle.reminders_opt_out = opt_out
        self.db.commit()
        return vehicle, "Reminders turned off" if opt_out else "Reminders turned on"
