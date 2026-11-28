"""Customers, vehicles, inventory, auth, permissions and validators."""

from decimal import Decimal

import pytest

from database.models import CustomerType, User
from services.auth_service import LOGIN_FAILED, AuthService, hash_password
from services.customer_service import CustomerService
from services.inventory_service import InventoryService
from services.permissions import accessible_pages, can_access_page, has_permission
from services.vehicle_service import VehicleService
from utils.validators import validate_license_plate, validate_vin

# ── Customers ────────────────────────────────────────────────────────────────


@pytest.mark.parametrize("ctype", list(CustomerType))
def test_customer_type_is_kept(db, ctype):
    """Regression: every type except 'standard' used to be silently replaced."""
    customer, _ = CustomerService(db).create("Priya", customer_type=ctype)
    assert customer.customer_type == ctype


def test_customer_validation(db):
    svc = CustomerService(db)
    assert svc.create("  ")[0] is None
    assert svc.create("A", customer_type="gold")[0] is None
    assert svc.create("A", email="not-an-email")[0] is None
    assert svc.create("A", phone="123")[0] is None


def test_customer_duplicate_email_is_case_insensitive(db):
    svc = CustomerService(db)
    svc.create("A", email="a@x.com")
    assert svc.create("B", email="A@X.com")[0] is None


def test_customer_update_keeps_own_email(db):
    svc = CustomerService(db)
    c, _ = svc.create("A", email="a@x.com")
    updated, msg = svc.update(c.id, name="A2", email="a@x.com")
    assert updated.name == "A2"


def test_cannot_delete_customer_with_vehicles(db, shop):
    ok, _ = CustomerService(db).delete(shop.customer.id)
    assert not ok


# ── Vehicles ─────────────────────────────────────────────────────────────────


def test_vehicle_plate_is_normalised_and_unique(db, shop):
    svc = VehicleService(db)
    v, _ = svc.create(shop.customer.id, "honda", "city", license_plate="gj-01 ab 1234")
    assert v.license_plate == "GJ01AB1234" and v.make == "Honda"
    dup, msg = svc.create(shop.customer.id, "Tata", "Nexon", license_plate="GJ01AB1234")
    assert dup is None and "license plate" in msg


def test_vehicle_mileage_cannot_go_down(db, shop):
    svc = VehicleService(db)
    v, _ = svc.create(shop.customer.id, "Tata", "Nexon", current_mileage=1000)
    assert svc.update(v.id, current_mileage=500)[0] is None
    assert svc.update(v.id, current_mileage=1500)[0].current_mileage == 1500


@pytest.mark.parametrize("plate", ["GJ01AB1234", "GJ-05-C-99", "MH12DE1433", "GJ 18 BX 4521"])
def test_valid_plates(plate):
    assert validate_license_plate(plate)[0]


@pytest.mark.parametrize("plate", ["GJ99AB1234", "GJ-01-1234-23", "12AB", "GJ01AB0000"])
def test_invalid_plates(plate):
    assert not validate_license_plate(plate)[0]


def test_vin_rules():
    assert validate_vin("MA3EYD81S00123456")[0]
    assert not validate_vin("MA3EYD81S0012345")[0]  # 16 chars
    assert not validate_vin("MA3EYD81O00123456")[0]  # contains O


# ── Inventory ────────────────────────────────────────────────────────────────


def test_sku_generated_from_category(db, shop):
    part, _ = InventoryService(db).create("Rotor", Decimal("900"), category="Brakes")
    assert part.sku == "BRK-002"  # BRK-001 exists in the fixture


def test_part_validation(db):
    svc = InventoryService(db)
    assert svc.create("X", -1)[0] is None
    assert svc.create("X", 10, stock_quantity=-1)[0] is None
    assert svc.create("X", "abc")[0] is None


def test_adjust_stock(db, shop):
    svc = InventoryService(db)
    assert svc.adjust_stock(shop.part.id, -11)[0] is None
    assert svc.adjust_stock(shop.part.id, 5)[0].stock_quantity == 15


def test_low_stock(db, shop):
    shop.part.reorder_level = 10
    db.commit()
    assert InventoryService(db).get_low_stock() == [shop.part]


# ── Auth & permissions ───────────────────────────────────────────────────────


def test_login_does_not_reveal_which_emails_exist(db):
    db.add(
        User(
            username="a",
            email="a@x.com",
            password_hash=hash_password("pw"),
            full_name="A",
            role="admin",
        )
    )
    db.commit()
    auth = AuthService(db)
    assert auth.authenticate_user("nobody@x.com", "pw") == (None, LOGIN_FAILED)
    assert auth.authenticate_user("a@x.com", "wrong") == (None, LOGIN_FAILED)
    user, _ = auth.authenticate_user(" A@X.com ", "pw")
    assert user is not None and user.last_login is not None


def test_permissions():
    assert has_permission("admin", "anything")
    assert has_permission("manager", "reports")
    assert not has_permission("cashier", "reports")
    assert not has_permission(None, "reports")
    assert can_access_page("cashier", "customers")  # read-only lookup
    assert not can_access_page("technician", "invoices")
    assert accessible_pages("technician") == ["dashboard", "service_orders", "inventory", "account"]
    assert not can_access_page("manager", "users") and not can_access_page("manager", "audit")
    assert can_access_page("admin", "audit")
