"""Each test gets a fresh in-memory SQLite database with a small catalogue.

Page smoke tests (test_pages.py) use the app's own engine, pointed at a throwaway
SQLite file below. This must run before any app module is imported.
"""

import os
import tempfile
from decimal import Decimal

os.environ["DATABASE_URL"] = f"sqlite:///{tempfile.mkdtemp()}/autosure_test.db"

import pytest
from sqlalchemy.orm import sessionmaker

from database.audit import set_actor
from database.connection import Base, make_engine
from database.models import Customer, Part, ServiceType, Technician, Vehicle


@pytest.fixture(autouse=True)
def _no_actor():
    """Each test starts with no logged-in user attached to audit entries."""
    set_actor(None)
    yield
    set_actor(None)


@pytest.fixture
def db():
    engine = make_engine("sqlite://")
    Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine, expire_on_commit=False)()
    yield session
    session.close()
    engine.dispose()


@pytest.fixture
def shop(db):
    """A customer with a vehicle, a technician, two services and one part (stock 10)."""
    customer = Customer(name="Arjun Patel", customer_type="regular")
    vehicle = Vehicle(customer=customer, make="Maruti Suzuki", model="Swift", year=2022)
    tech = Technician(name="Vikram Singh", employee_id="TECH-001")
    other_tech = Technician(name="Deepak Mehta", employee_id="TECH-002")
    oil = ServiceType(name="Oil Change", standard_hours=Decimal("0.5"), base_price=Decimal("1200"))
    wash = ServiceType(name="Car Wash", standard_hours=Decimal("0.5"), base_price=Decimal("200"))
    part = Part(sku="BRK-001", name="Brake Pads", selling_price=Decimal("2000"), stock_quantity=10)
    db.add_all([customer, vehicle, tech, other_tech, oil, wash, part])
    db.commit()

    class Shop:
        pass

    s = Shop()
    s.customer, s.vehicle, s.tech, s.other_tech = customer, vehicle, tech, other_tech
    s.oil, s.wash, s.part = oil, wash, part
    return s
