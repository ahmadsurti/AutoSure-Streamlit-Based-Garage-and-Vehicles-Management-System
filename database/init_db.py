"""Bring the database schema up to date, then load demo data. Safe to re-run.

python -m database.init_db            # migrate + demo data
python -m database.init_db --no-demo  # migrate only (a real workshop's database)
"""

import sys
from decimal import Decimal
from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy import inspect

from database.connection import SessionLocal, engine
from database.models import Customer, Part, ServiceType, Technician, User, Vehicle
from services.auth_service import hash_password

ALEMBIC_INI = Path(__file__).resolve().parent.parent / "alembic.ini"
BASELINE = "0001"  # the schema Phase 1 created with create_all(), before migrations existed


def migrate() -> None:
    """Apply all Alembic migrations. Databases made before migrations existed are adopted."""
    cfg = Config(str(ALEMBIC_INI))
    tables = set(inspect(engine).get_table_names())
    if tables and "alembic_version" not in tables:
        print(f"Existing database without migration history: marking it as {BASELINE}.")
        command.stamp(cfg, BASELINE)
    command.upgrade(cfg, "head")
    print("Schema is up to date.\n")


def seed_users(db):
    print("Seeding users...")
    users = [
        ("admin", "admin@carservice.com", "Admin@123", "Rajesh Kumar", "admin"),
        ("manager", "manager@carservice.com", "Manager@123", "Priya Sharma", "manager"),
        ("cashier", "cashier@carservice.com", "Cashier@123", "Amit Patel", "cashier"),
        ("tech1", "tech1@carservice.com", "Tech@123", "Vikram Singh", "technician"),
        ("tech2", "tech2@carservice.com", "Tech@123", "Deepak Mehta", "technician"),
        ("tech3", "tech3@carservice.com", "Tech@123", "Suresh Rao", "technician"),
        ("tech4", "tech4@carservice.com", "Tech@123", "Anil Desai", "technician"),
        ("tech5", "tech5@carservice.com", "Tech@123", "Kiran Joshi", "technician"),
    ]
    for username, email, password, full_name, role in users:
        if db.query(User).filter(User.email == email).first():
            continue
        db.add(
            User(
                username=username,
                email=email,
                password_hash=hash_password(password),
                full_name=full_name,
                role=role,
                is_active=True,
            )
        )
    db.commit()
    print("Users seeded.\n")


def seed_technicians(db):
    print("Seeding technicians...")
    techs = [
        ("Vikram Singh", "TECH-001", "Engine & Transmission", Decimal("600.00"), "+91 98765 43201"),
        (
            "Deepak Mehta",
            "TECH-002",
            "Electrical & Electronics",
            Decimal("550.00"),
            "+91 98765 43202",
        ),
        ("Suresh Rao", "TECH-003", "Brakes & Suspension", Decimal("500.00"), "+91 98765 43203"),
        ("Anil Desai", "TECH-004", "AC & Cooling Systems", Decimal("520.00"), "+91 98765 43204"),
        ("Kiran Joshi", "TECH-005", "General Service", Decimal("480.00"), "+91 98765 43205"),
    ]
    for name, emp_id, specialty, rate, phone in techs:
        if db.query(Technician).filter(Technician.employee_id == emp_id).first():
            continue
        db.add(
            Technician(
                name=name, employee_id=emp_id, specialty=specialty, hourly_rate=rate, phone=phone
            )
        )
    db.commit()

    # Link each technician login to the technician record with the same name.
    technicians = {t.name: t for t in db.query(Technician).all()}
    for user in db.query(User).filter(User.role == "technician"):
        if user.full_name in technicians:
            user.technician_id = technicians[user.full_name].id
    db.commit()
    print("Technicians seeded.\n")


def seed_service_types(db):
    print("Seeding service catalog...")
    services = [
        ("Basic Car Wash", "Exterior wash and dry", "Cleaning", Decimal("0.5"), Decimal("200.00")),
        (
            "Engine Oil Change - Synthetic",
            "Synthetic oil change with filter",
            "Maintenance",
            Decimal("0.5"),
            Decimal("1200.00"),
        ),
        (
            "Brake Pad Replacement - Front",
            "Front brake pad replacement (labor)",
            "Brakes",
            Decimal("1.5"),
            Decimal("1200.00"),
        ),
        (
            "Tire Rotation",
            "Four tire rotation and pressure check",
            "Maintenance",
            Decimal("0.5"),
            Decimal("300.00"),
        ),
        (
            "Engine Diagnostic",
            "Computer diagnostic scan",
            "Diagnostics",
            Decimal("1.0"),
            Decimal("800.00"),
        ),
        (
            "AC Gas Recharge",
            "AC refrigerant recharge",
            "Climate Control",
            Decimal("1.0"),
            Decimal("1200.00"),
        ),
        (
            "Battery Replacement",
            "Battery test and replacement (labor)",
            "Electrical",
            Decimal("0.5"),
            Decimal("300.00"),
        ),
        (
            "Wheel Alignment",
            "Four-wheel alignment",
            "Suspension",
            Decimal("1.0"),
            Decimal("1000.00"),
        ),
    ]
    for name, desc, category, hours, price in services:
        if db.query(ServiceType).filter(ServiceType.name == name).first():
            continue
        db.add(
            ServiceType(
                name=name,
                description=desc,
                category=category,
                standard_hours=hours,
                base_price=price,
            )
        )
    db.commit()
    print("Service types seeded.\n")


def seed_parts(db):
    print("Seeding inventory...")
    parts = [
        (
            "OIL-001",
            "Engine Oil 5W-30 Synthetic (4L)",
            "Fluids",
            Decimal("1200.00"),
            Decimal("1800.00"),
            50,
            20,
        ),
        (
            "FLT-001",
            "Oil Filter - Standard",
            "Filters",
            Decimal("150.00"),
            Decimal("300.00"),
            100,
            30,
        ),
        (
            "BRK-001",
            "Brake Pads - Front Ceramic",
            "Brakes",
            Decimal("1200.00"),
            Decimal("2000.00"),
            25,
            10,
        ),
        (
            "ELC-001",
            "Car Battery 12V 65Ah",
            "Electrical",
            Decimal("3500.00"),
            Decimal("5500.00"),
            12,
            5,
        ),
        (
            "IGN-001",
            "Spark Plugs (Set of 4)",
            "Ignition",
            Decimal("600.00"),
            Decimal("1000.00"),
            30,
            10,
        ),
        (
            "EXT-001",
            "Wiper Blades (Pair)",
            "Exterior",
            Decimal("300.00"),
            Decimal("600.00"),
            45,
            15,
        ),
    ]
    for sku, name, category, cost, sell, stock, reorder in parts:
        if db.query(Part).filter(Part.sku == sku).first():
            continue
        db.add(
            Part(
                sku=sku,
                name=name,
                category=category,
                cost_price=cost,
                selling_price=sell,
                stock_quantity=stock,
                reorder_level=reorder,
                location="Shelf A-1",
                is_active=True,
            )
        )
    db.commit()
    print("Parts seeded.\n")


def seed_phase2(db):
    """GST codes, suppliers, a low-stock part, an estimate, notes and follow-ups. Idempotent."""
    from datetime import date, timedelta

    from database.models import CustomerActivity, OrderStatus, ServiceOrder
    from services.customer_service import CustomerService
    from services.service_order_service import ServiceOrderService

    print("Seeding GST codes, suppliers and CRM demo data...")
    catalogue = {  # sku: (HSN code, GST rate, supplier)
        "OIL-001": ("2710", "0.18", "Castrol Distributors"),
        "OIL-002": ("3820", "0.18", "Castrol Distributors"),
        "FLT-001": ("8421", "0.18", "Bosch Auto Parts"),
        "BRK-001": ("8708", "0.28", "Bosch Auto Parts"),
        "ELC-001": ("8507", "0.28", "Exide Batteries"),
        "IGN-001": ("8511", "0.18", "Bosch Auto Parts"),
        "EXT-001": ("8512", "0.18", "Bosch Auto Parts"),
    }
    if not db.query(Part).filter(Part.sku == "OIL-002").first():  # low stock on purpose
        db.add(
            Part(sku="OIL-002", name="Coolant (1L)", category="Fluids", cost_price=Decimal("250"),
                 selling_price=Decimal("400"), stock_quantity=3, reorder_level=10, location="Shelf A-2")
        )  # fmt: skip
        db.flush()
    for part in db.query(Part).filter(Part.sku.in_(catalogue)):
        hsn, rate, supplier = catalogue[part.sku]
        if not part.hsn_code:
            part.hsn_code, part.gst_rate = hsn, Decimal(rate)
        part.supplier = part.supplier or supplier
    fleet = db.query(Customer).filter(Customer.email == "orders@gujaratauto.com").first()
    if fleet and not fleet.gstin:
        fleet.gstin = "24AABCG1234A1Z5"
    db.commit()

    if not db.query(ServiceOrder).filter(ServiceOrder.status == OrderStatus.ESTIMATE).first():
        scorpio = db.query(Vehicle).filter(Vehicle.license_plate == "GJ01JK7890").first()
        diagnostic = db.query(ServiceType).filter(ServiceType.name == "Engine Diagnostic").first()
        if scorpio and diagnostic:
            orders = ServiceOrderService(db)
            quote, _ = orders.create(
                scorpio.customer_id, scorpio.id, [diagnostic.id],
                complaint="Service overdue; brakes feel soft", estimate=True,
            )  # fmt: skip
            pads = db.query(Part).filter(Part.sku == "BRK-001").first()
            if quote and pads:
                orders.add_part(quote.id, pads.id, 1)

    if not db.query(CustomerActivity).first():
        crm = CustomerService(db)
        by_email = {c.email: c for c in db.query(Customer)}
        today = date.today()
        if c := by_email.get("priya.desai@email.com"):
            crm.add_note(c.id, "Prefers pickup and drop. Call after 6 pm.", None)
        if c := by_email.get("orders@gujaratauto.com"):
            crm.add_task(c.id, "Send the fleet AMC proposal", today + timedelta(days=1), None)
        if c := by_email.get("rahul.shah@email.com"):
            crm.add_task(c.id, "Call about the AC check-up", today - timedelta(days=1), None)
    print("Phase 2 demo data seeded.\n")


def seed_customers(db):
    print("Seeding customers...")
    customers = [
        (
            "Arjun Patel",
            "+91 98765 11111",
            "arjun.patel@email.com",
            "123 MG Road, Ahmedabad, Gujarat 380001",
            "regular",
        ),
        (
            "Priya Desai",
            "+91 98765 22222",
            "priya.desai@email.com",
            "456 CG Road, Ahmedabad, Gujarat 380009",
            "vip",
        ),
        (
            "Rahul Shah",
            "+91 98765 33333",
            "rahul.shah@email.com",
            "789 SG Highway, Ahmedabad, Gujarat 380015",
            "regular",
        ),
        (
            "Neha Mehta",
            "+91 98765 44444",
            "neha.mehta@email.com",
            "321 Satellite Road, Ahmedabad, Gujarat 380015",
            "regular",
        ),
        (
            "Gujarat Auto Parts Ltd",
            "+91 98765 55555",
            "orders@gujaratauto.com",
            "555 GIDC Estate, Vatva, Ahmedabad",
            "wholesale",
        ),
    ]
    for name, phone, email, address, ctype in customers:
        if db.query(Customer).filter(Customer.email == email).first():
            continue
        db.add(Customer(name=name, phone=phone, email=email, address=address, customer_type=ctype))
    db.commit()
    print("Customers seeded.\n")


def seed_vehicles(db):
    print("Seeding vehicles...")
    customers = db.query(Customer).all()
    vehicles = [
        ("Maruti Suzuki", "Swift", 2022, "GJ01AB1234", "MA3EYD81S00123456", "Red", 15000),
        ("Hyundai", "Creta", 2021, "GJ01CD5678", "MALH11CKXM1234567", "White", 28000),
        ("Tata", "Nexon", 2023, "GJ01EF9012", "MAT622HPXN1234567", "Blue", 8000),
        ("Honda", "City", 2020, "GJ01GH3456", "MRHGM26608P123456", "Silver", 45000),
        ("Mahindra", "Scorpio", 2019, "GJ01JK7890", "MA1TA2GKXJ1234567", "Black", 62000),
    ]
    for i, (make, model, year, plate, vin, color, mileage) in enumerate(vehicles):
        if i >= len(customers) or db.query(Vehicle).filter(Vehicle.license_plate == plate).first():
            continue
        db.add(
            Vehicle(
                customer_id=customers[i].id,
                make=make,
                model=model,
                year=year,
                license_plate=plate,
                vin=vin,
                color=color,
                current_mileage=mileage,
            )
        )
    db.commit()
    print("Vehicles seeded.\n")


def seed_work_orders(db):
    """A few orders in different states, created through the services so all rules apply."""
    from database.models import OrderStatus as S
    from database.models import ServiceOrder
    from services.invoice_service import InvoiceService
    from services.service_order_service import ServiceOrderService

    print("Seeding work orders...")
    if db.query(ServiceOrder).count():
        print("Work orders already present, skipped.\n")
        return
    orders, invoices = ServiceOrderService(db), InvoiceService(db)
    vehicles = db.query(Vehicle).order_by(Vehicle.id).all()
    services = {s.name: s.id for s in db.query(ServiceType).all()}
    parts = {p.sku: p.id for p in db.query(Part).all()}
    techs = db.query(Technician).order_by(Technician.id).all()

    def order(vehicle, service_names, tech, complaint):
        o, _ = orders.create(
            vehicle.customer_id,
            vehicle.id,
            [services[n] for n in service_names],
            complaint=complaint,
            technician_id=tech.id,
            odometer_km=(vehicle.current_mileage or 0) + 450,  # driven since it was registered
        )
        return o

    # 1. Finished, invoiced and partly paid.
    o = order(vehicles[0], ["Engine Oil Change - Synthetic"], techs[4], "Service due at 15,000 km")
    orders.add_part(o.id, parts["OIL-001"], 1)
    orders.add_part(o.id, parts["FLT-001"], 1)
    orders.update_status(o.id, S.IN_PROGRESS)
    orders.update_status(o.id, S.COMPLETED, "Oil and filter replaced")
    inv, _ = invoices.create_from_order(o.id)
    invoices.add_payment(inv.id, 2000, "upi", reference="UPI-DEMO-001")

    # 2. Finished, waiting to be billed.
    o = order(
        vehicles[1], ["Brake Pad Replacement - Front"], techs[2], "Brakes squeal when stopping"
    )
    orders.add_part(o.id, parts["BRK-001"], 1)
    orders.update_status(o.id, S.IN_PROGRESS)
    orders.update_status(o.id, S.COMPLETED, "Front pads worn out, replaced")

    # 3. In the workshop now.
    o = order(vehicles[2], ["AC Gas Recharge"], techs[3], "AC not cooling")
    orders.update_status(o.id, S.IN_PROGRESS, "Low refrigerant, checking for leaks")

    # 4. Just booked.
    order(vehicles[3], ["Wheel Alignment", "Tire Rotation"], techs[0], "Car pulls to the left")
    print("Work orders seeded.\n")


def seed_service_schedules(db):
    """Give vehicles without a schedule one, so the Reminders page has something to show."""
    from datetime import date, timedelta

    from services.reminder_service import add_months

    print("Seeding service schedules...")
    today = date.today()
    plans = {  # license plate -> (last service, next service)
        "GJ01JK7890": (add_months(today, -7), add_months(today, -1)),  # overdue
        "GJ01GH3456": (add_months(today, -6) + timedelta(days=3), today + timedelta(days=3)),
        "GJ01EF9012": (add_months(today, -5), today + timedelta(days=20)),
    }
    for vehicle in db.query(Vehicle).filter(Vehicle.license_plate.in_(plans)):
        if vehicle.next_service_date is None:
            vehicle.last_service_date, vehicle.next_service_date = plans[vehicle.license_plate]
            vehicle.next_service_km = (vehicle.current_mileage or 0) + 5000
    db.commit()
    print("Service schedules seeded.\n")


def main():
    print("=" * 50)
    print("AutoSure — database setup")
    print("=" * 50 + "\n")

    migrate()
    if "--no-demo" in sys.argv:
        return
    db = SessionLocal()
    try:
        seed_users(db)
        seed_technicians(db)
        seed_service_types(db)
        seed_parts(db)
        seed_customers(db)
        seed_vehicles(db)
        seed_work_orders(db)
        seed_service_schedules(db)
        seed_phase2(db)
        print("=" * 50)
        print("Done. Demo logins: admin@carservice.com / Admin@123")
        print("=" * 50)
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


if __name__ == "__main__":
    main()
