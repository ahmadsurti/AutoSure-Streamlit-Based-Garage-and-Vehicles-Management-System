"""Service reminders: scheduling, who is due, WhatsApp links, logging, snooze, opt-out."""

from datetime import date, timedelta
from urllib.parse import unquote

import pytest

from database.models import OrderStatus as S
from database.models import ServiceReminder
from services.reminder_service import ReminderService, add_months, whatsapp_number
from services.service_order_service import ServiceOrderService

TODAY = date.today()


@pytest.fixture
def reminders(db):
    return ReminderService(db)


def due_ids(reminders, **kw) -> list[int]:
    return [d.vehicle.id for d in reminders.due(**kw)]


# ── Helpers ──────────────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("start", "months", "expected"),
    [
        (date(2026, 1, 31), 1, date(2026, 2, 28)),  # clamped to month end
        (date(2028, 1, 31), 1, date(2028, 2, 29)),  # leap year
        (date(2026, 11, 15), 6, date(2027, 5, 15)),  # crosses the year
        (date(2026, 3, 10), -7, date(2025, 8, 10)),  # backwards
    ],
)
def test_add_months(start, months, expected):
    assert add_months(start, months) == expected


@pytest.mark.parametrize(
    ("phone", "expected"),
    [
        ("+91 98765 11111", "919876511111"),
        ("98765 11111", "919876511111"),
        ("098765-11111", "919876511111"),
        ("12345", None),
        (None, None),
    ],
)
def test_whatsapp_number(phone, expected):
    assert whatsapp_number(phone) == expected


# ── Scheduling from work orders ──────────────────────────────────────────────


def test_completing_an_order_schedules_next_service(db, shop):
    orders = ServiceOrderService(db)
    order, _ = orders.create(shop.customer.id, shop.vehicle.id, [shop.oil.id], odometer_km=15_000)
    assert shop.vehicle.current_mileage == 15_000
    orders.update_status(order.id, S.IN_PROGRESS)
    orders.update_status(order.id, S.COMPLETED)
    assert shop.vehicle.last_service_date == TODAY
    assert shop.vehicle.next_service_date == add_months(TODAY, 6)
    assert shop.vehicle.next_service_km == 25_000


def test_odometer_cannot_go_backwards(db, shop):
    shop.vehicle.current_mileage = 20_000
    order, msg = ServiceOrderService(db).create(
        shop.customer.id, shop.vehicle.id, odometer_km=19_000
    )
    assert order is None and "20,000" in msg


def test_manual_schedule(db, shop, reminders):
    shop.vehicle.current_mileage = 10_000
    assert reminders.set_schedule(shop.vehicle.id, TODAY, 9_000)[0] is None  # below odometer
    vehicle, _ = reminders.set_schedule(shop.vehicle.id, TODAY + timedelta(days=2), 12_000)
    assert vehicle.next_service_date == TODAY + timedelta(days=2)


# ── Who is due ───────────────────────────────────────────────────────────────


def test_due_window_and_order(db, shop, reminders):
    shop.vehicle.next_service_date = TODAY + timedelta(days=5)
    overdue = type(shop.vehicle)(
        customer=shop.customer,
        make="Tata",
        model="Nexon",
        next_service_date=TODAY - timedelta(days=10),
    )
    later = type(shop.vehicle)(
        customer=shop.customer,
        make="Honda",
        model="City",
        next_service_date=TODAY + timedelta(days=20),
    )
    db.add_all([overdue, later])
    db.commit()

    due = reminders.due()  # default window: 7 days
    assert [d.vehicle.id for d in due] == [overdue.id, shop.vehicle.id]  # most urgent first
    assert due[0].overdue and due[0].days_left == -10
    assert later.id in due_ids(reminders, within_days=30)


def test_due_by_kilometres(db, shop, reminders):
    shop.vehicle.current_mileage, shop.vehicle.next_service_km = 30_500, 30_000
    db.commit()
    [item] = reminders.due()
    assert item.km_due and item.overdue


def test_snooze_opt_out_and_ownerless_are_hidden(db, shop, reminders):
    shop.vehicle.next_service_date = TODAY
    db.commit()
    assert due_ids(reminders) == [shop.vehicle.id]

    reminders.snooze(shop.vehicle.id, 7)
    assert due_ids(reminders) == []
    assert due_ids(reminders, today=TODAY + timedelta(days=7)) == [shop.vehicle.id]

    shop.vehicle.remind_after = None
    reminders.set_opt_out(shop.vehicle.id, True)
    assert due_ids(reminders) == []

    reminders.set_opt_out(shop.vehicle.id, False)
    shop.vehicle.customer_id = None
    db.commit()
    assert due_ids(reminders) == []


def test_completed_service_clears_snooze(db, shop, reminders):
    shop.vehicle.remind_after = TODAY + timedelta(days=30)
    ReminderService.schedule_next_service(shop.vehicle, 1000)
    assert shop.vehicle.remind_after is None


# ── Contacting ───────────────────────────────────────────────────────────────


def test_whatsapp_link_has_the_message(db, shop, reminders):
    shop.customer.phone = "98765 11111"
    shop.vehicle.license_plate = "GJ01AB1234"
    shop.vehicle.next_service_date = TODAY + timedelta(days=3)
    link = reminders.whatsapp_link(shop.vehicle)
    assert link.startswith("https://wa.me/919876511111?text=")
    text = unquote(link.split("text=")[1])
    assert (
        "Arjun" in text
        and "GJ01AB1234" in text
        and f"{shop.vehicle.next_service_date:%d %b %Y}" in text
    )
    assert "custom" in unquote(reminders.whatsapp_link(shop.vehicle, "custom message"))


def test_no_link_without_mobile(shop, reminders):
    shop.customer.phone = None
    assert reminders.whatsapp_link(shop.vehicle) is None


def test_log_sent_records_and_hides_for_a_few_days(db, shop, reminders):
    shop.vehicle.next_service_date = TODAY
    db.commit()
    reminder, _ = reminders.log_sent(shop.vehicle.id, "whatsapp", sent_by=None, note="sent")
    assert reminder.due_date == TODAY
    assert db.query(ServiceReminder).count() == 1
    assert due_ids(reminders) == []  # don't nag twice while they reply
    assert due_ids(reminders, today=TODAY + timedelta(days=3)) == [shop.vehicle.id]
    assert reminders.log_sent(shop.vehicle.id, "pigeon", None)[0] is None


def test_greeting_uses_first_name_for_people_full_name_for_businesses(shop, reminders):
    assert reminders.message(shop.vehicle).startswith("Namaste Arjun!")
    shop.customer.name, shop.customer.customer_type = "Gujarat Auto Parts Ltd", "wholesale"
    assert reminders.message(shop.vehicle).startswith("Namaste Gujarat Auto Parts Ltd!")
