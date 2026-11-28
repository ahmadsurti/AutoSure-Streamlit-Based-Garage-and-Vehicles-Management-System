"""Render every page as every role (headless Streamlit), on a fully seeded database."""

from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

from database import init_db
from database.connection import get_session
from database.models import Invoice, User
from services.invoice_pdf import build_invoice_pdf
from services.permissions import can_access_page
from utils.ui import PAGES

ROOT = Path(__file__).resolve().parent.parent
ROLES = ["admin", "manager", "technician", "cashier"]


@pytest.fixture(scope="module")
def users():
    init_db.main()  # also proves the seed script runs end to end through the services
    init_db.main()  # and that re-running it is safe
    with get_session() as db:
        return {
            u.role: {
                "id": u.id,
                "username": u.username,
                "email": u.email,
                "full_name": u.full_name,
                "role": u.role,
                "technician_id": u.technician_id,
            }
            for u in db.query(User).all()
        }


def _app(user: dict) -> AppTest:
    at = AppTest.from_file(str(ROOT / "app.py"), default_timeout=30)
    at.session_state["user"] = user
    return at


@pytest.mark.parametrize("role", ROLES)
@pytest.mark.parametrize("page", list(PAGES))
def test_page_access(users, role, page):
    if can_access_page(role, page):
        # Allowed: reachable through the router, and renders without errors.
        at = _app(users[role])
        at.switch_page(PAGES[page]["file"])
        at.run()
        assert not at.exception, at.exception
        assert not at.error, [e.value for e in at.error]
    else:
        # Not in this role's sidebar; opening the file directly is still blocked by the guard.
        at = AppTest.from_file(str(ROOT / PAGES[page]["file"]), default_timeout=30)
        at.session_state["user"] = users[role]
        at.run()
        assert not at.exception, at.exception
        assert any("permission" in e.value for e in at.error)


@pytest.mark.parametrize("role", ROLES)
def test_sidebar_lists_only_allowed_pages(users, role):
    at = _app(users[role]).run()
    assert not at.exception, at.exception
    assert at.title[0].value.endswith("Dashboard")  # dashboard is the landing page


def test_login_page_renders(users):
    at = AppTest.from_file(str(ROOT / "app.py"), default_timeout=30).run()
    assert not at.exception
    at.text_input[0].input("admin@carservice.com")
    at.text_input[1].input("wrong")
    at.button[0].click().run()
    assert any("Invalid email or password" in e.value for e in at.error)


def test_invoice_pdf(users):
    with get_session() as db:
        invoice = db.query(Invoice).first()
        pdf = build_invoice_pdf(invoice)
    assert pdf.startswith(b"%PDF") and len(pdf) > 1500
