"""Audit trail and user management."""

import json

import pytest

from database.audit import set_actor
from database.models import AuditLog, OrderStatus, User
from services.audit_service import AuditService, describe_changes
from services.auth_service import AuthService, hash_password, password_problem
from services.customer_service import CustomerService
from services.service_order_service import ServiceOrderService
from services.user_service import UserService


@pytest.fixture
def admin(db):
    user = User(
        username="admin", email="admin@x.com", full_name="Admin", role="admin",
        password_hash=hash_password("Admin@123"),
    )  # fmt: skip
    db.add(user)
    db.commit()
    return user


def entries(db, **filters) -> list[AuditLog]:
    return db.query(AuditLog).filter_by(**filters).order_by(AuditLog.id).all()


# ── Audit trail ──────────────────────────────────────────────────────────────


def test_changes_are_recorded_with_actor_and_diff(db, admin, shop):
    set_actor(admin.id)
    orders = ServiceOrderService(db)
    order, _ = orders.create(shop.customer.id, shop.vehicle.id, [shop.oil.id])
    orders.update_status(order.id, OrderStatus.IN_PROGRESS, "Checking oil")

    created = entries(db, entity="service_orders", action="create")
    assert created[0].user_id == admin.id and created[0].label == order.order_number
    update = entries(db, entity="service_orders", action="update")[-1]
    changes = json.loads(update.changes)
    assert changes["status"] == ["pending", "in_progress"]
    assert changes["diagnosis"] == [None, "Checking oil"]
    assert "status: pending → in_progress" in describe_changes(update)


def test_rolled_back_changes_are_not_logged(db, shop):
    """The audit row is written in the same transaction as the change."""
    before = db.query(AuditLog).count()
    shop.customer.name = "Changed"
    db.flush()
    db.rollback()
    assert db.query(AuditLog).count() == before


def test_noise_fields_and_passwords(db, admin):
    set_actor(admin.id)
    AuthService(db).authenticate_user("admin@x.com", "Admin@123")  # touches last_login only
    assert not entries(db, entity="users", action="update")
    UserService(db).reset_password(admin.id, "NewPass123")
    change = json.loads(entries(db, entity="users", action="update")[-1].changes)
    assert change["password_hash"] == ["***", "*** (changed)"]  # never the hash itself


def test_logins_are_audited(db, admin):
    auth = AuthService(db)
    auth.authenticate_user("admin@x.com", "wrong")
    auth.authenticate_user("ghost@x.com", "whatever")
    auth.authenticate_user("admin@x.com", "Admin@123")
    assert [e.action for e in entries(db, entity="users") if e.action.startswith("login")] == [
        "login_failed",
        "login_failed",
        "login",
    ]
    assert entries(db, action="login")[0].user_id == admin.id


def test_search_and_history(db, admin, shop):
    set_actor(admin.id)
    CustomerService(db).update(shop.customer.id, name="Arjun P.")
    audit = AuditService(db)
    assert audit.search(entity="customers", text="Arjun P.")
    assert audit.history("customers", shop.customer.id)[0].action == "update"
    assert audit.search(user_id=admin.id)


# ── Users ────────────────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("password", "ok"),
    [("short1", False), ("allletters", False), ("12345678", False), ("Garage2026", True)],
)
def test_password_policy(password, ok):
    assert (password_problem(password) is None) == ok


def test_create_user_and_login(db):
    svc = UserService(db)
    user, msg = svc.create("rkumar", "R@X.com", "Rajesh Kumar", "cashier", "Garage2026")
    assert user and user.email == "r@x.com"
    assert AuthService(db).authenticate_user("r@x.com", "Garage2026")[0] is not None


def test_create_user_validation(db, admin):
    svc = UserService(db)
    assert svc.create("1bad", "a@x.com", "A", "cashier", "Garage2026")[0] is None
    assert svc.create("good", "admin@x.com", "A", "cashier", "Garage2026")[0] is None  # email taken
    assert svc.create("good", "a@x.com", "A", "owner", "Garage2026")[0] is None  # bad role
    assert svc.create("good", "a@x.com", "A", "cashier", "weak")[0] is None


def test_technician_user_gets_technician_record(db, shop):
    svc = UserService(db)
    fresh, _ = svc.create("newtech", "nt@x.com", "New Tech", "technician", "Garage2026")
    assert fresh.technician is not None and fresh.technician.name == "New Tech"
    linked, _ = svc.create("vikram", "v@x.com", "Vikram", "technician", "Garage2026", shop.tech.id)
    assert linked.technician_id == shop.tech.id
    assert shop.tech not in svc.unlinked_technicians()


def test_admin_guard_rails(db, admin):
    svc = UserService(db)
    assert svc.update(admin.id, actor_id=admin.id, is_active=False)[0] is None  # not yourself
    other, _ = svc.create("second", "s@x.com", "Second", "manager", "Garage2026")
    updated, msg = svc.update(admin.id, actor_id=other.id, role="manager")
    assert updated is None and "at least one active admin" in msg
    svc.update(other.id, actor_id=admin.id, role="admin")
    assert svc.update(admin.id, actor_id=other.id, is_active=False)[0] is not None


def test_deactivated_user_cannot_log_in(db, admin):
    svc = UserService(db)
    user, _ = svc.create("cash", "c@x.com", "Cash", "cashier", "Garage2026")
    svc.update(user.id, actor_id=admin.id, is_active=False)
    assert AuthService(db).authenticate_user("c@x.com", "Garage2026")[0] is None


def test_change_own_password(db, admin):
    svc = UserService(db)
    assert not svc.change_own_password(admin.id, "wrong", "Garage2026")[0]
    assert not svc.change_own_password(admin.id, "Admin@123", "Admin@123")[0]
    assert svc.change_own_password(admin.id, "Admin@123", "Garage2026")[0]
    assert AuthService(db).authenticate_user("admin@x.com", "Garage2026")[0] is not None
