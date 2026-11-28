# AutoSure

[![Python](https://img.shields.io/badge/Python-3.11%2B-blue?logo=python&logoColor=white)](https://www.python.org/)
[![Streamlit](https://img.shields.io/badge/Streamlit-1.40%2B-FF4B4B?logo=streamlit&logoColor=white)](https://streamlit.io/)
[![SQLAlchemy](https://img.shields.io/badge/SQLAlchemy-2.0-red)](https://www.sqlalchemy.org/)
[![Tests](https://img.shields.io/badge/tests-171%20passing-success)](tests/)
[![License](https://img.shields.io/badge/License-Apache%202.0-blue.svg)](LICENSE)

A CRM and workshop manager for Indian garages: estimates, work orders, a job board, GST tax
invoices, payments, service reminders on WhatsApp, a 360° customer view with follow-ups, parts
inventory with purchase orders, and reports. Built with **Streamlit** and **SQLAlchemy** on a
single local **SQLite** file: no server, no setup.

---

## Features

| Area | What it does |
|---|---|
| **Estimates** | Quote labour and parts first and send the itemised estimate (with GST) on WhatsApp in one click. Nothing leaves stock until the customer approves; approval turns it into a work order (all parts reserved or none). |
| **Work orders & job board** | Book a vehicle in with services from the catalogue, assign a technician, and move it through a fixed workflow (pending → in progress → completed → invoiced). A kanban job board moves jobs along with one click. Parts are taken from stock atomically. |
| **Service reminders** | Completing a work order schedules the next service (6 months or +10,000 km by default). A Reminders screen lists who is overdue or due soon, opens WhatsApp with the message already typed, and logs who contacted whom. Snooze or opt out per vehicle. |
| **GST tax invoices** | One click from a completed order. Each line is taxed at its own rate (HSN/SAC codes, 0–28% slabs); CGST + SGST inside the shop's state, IGST for out-of-state GSTINs; the discount lowers the taxable value. Financial-year invoice numbers (`INV/26-27/0001`). PDF with both GSTINs, place of supply and amount in words. Record cash, UPI, card or cheque payments (partial payments supported). |
| **Inventory & purchase orders** | Parts with auto-generated SKUs (`BRK-004`), HSN codes and GST rates, stock adjustments, low-stock alerts. Low-stock parts become suggested purchase orders per supplier; receiving a delivery adds the stock and updates cost prices. |
| **Customer 360** | One view per customer: visits, lifetime billing, balance, last visit, and a timeline of every order, estimate, invoice, payment, reminder and note. Notes and dated follow-ups ("call about the AC quote"), a follow-ups list, and an "at risk" list of customers not seen in 6 months. |
| **Vehicles** | Indian registration numbers (`GJ-01-AB-1234`) and VINs are validated; each vehicle keeps its service history and schedule. Business customers can carry a GSTIN. |
| **Reports** | Revenue, daily collections, work-order mix, customers and stock for 7, 30 or 90 days or 12 months, plus a PDF summary. |
| **Roles & users** | Admin, Manager, Technician and Cashier each see only their own pages. Technicians can only update orders assigned to them. Admins create logins, change roles, deactivate accounts (effective immediately) and reset passwords. Everyone can change their own password. |
| **Audit log** | Every change to customers, vehicles, orders, stock, invoices, payments and users is recorded automatically: who, when, and field-by-field before → after. Logins and failed logins too. Each work order shows its own history. |

### Work order workflow

| From | Can move to |
|---|---|
| estimate | pending (customer approved: parts are taken from stock now), declined |
| declined | estimate (customer changed their mind) |
| pending | in progress, waiting for parts, cancelled |
| in progress | waiting for parts, completed, cancelled |
| waiting for parts | in progress, cancelled |
| completed | invoiced (by creating an invoice), in progress (reopen) |
| invoiced | completed (only by cancelling the invoice) |
| cancelled | pending (reopen) |

The rules live in `ALLOWED_TRANSITIONS` in `services/service_order_service.py`.

Parts can only be added or removed while an order is open, so a billed order can't change afterwards.

---

## Quick start

Requires Python 3.11 or newer. No database server is needed: data goes into a local `autosure.db` file.

```bash
git clone https://github.com/ahmadsurti/AutoSure-Streamlit-Based-Garage-and-Vehicles-Management-System.git autosure
cd autosure

python -m venv .venv
# Windows: .venv\Scripts\activate      macOS/Linux: source .venv/bin/activate

pip install -r requirements-dev.txt
python -m database.init_db    # run migrations + load demo data (safe to re-run)
streamlit run app.py          # http://localhost:8501
```

### Demo logins

| Role | Email | Password | Sees |
|---|---|---|---|
| Admin | admin@carservice.com | Admin@123 | Everything, including users and the audit log |
| Manager | manager@carservice.com | Manager@123 | Everything except user admin |
| Cashier | cashier@carservice.com | Cashier@123 | Invoices, service reminders, customer lookup, work orders (read-only) |
| Technician | tech1@carservice.com … tech5 | Tech@123 | Their own work orders, stock (read-only) |

> **Why SQLite?** One workshop, one file: it backs up by copying `autosure.db`. Moving to a
> hosted database (e.g. Supabase/Postgres) for a client is a contained change in
> `database/connection.py`; the services and migrations don't care.

---

## Project structure

```
app.py                 Entry point and router: login, then a sidebar with only the role's pages
config.py              Settings from environment variables / .env
database/
  connection.py        SQLite engine (atomic transactions) + get_session()
  models.py            ORM models and allowed values (Role, OrderStatus, …), the schema's source of truth
  audit.py             Automatic audit trail: one hook records every create/update/delete
  init_db.py           Runs migrations, then loads demo data
migrations/            Alembic schema versions (0001 baseline … 0004 estimates/GST/CRM/purchase orders)
services/              Business rules: no Streamlit here, fully unit-tested
  service_order_service.py   Estimates and work orders, status workflow, parts and atomic stock
  invoice_service.py         GST invoices, discounts, payments, cancellation
  gst.py                     CGST/SGST vs IGST, GSTIN check, financial year, amount in words
  customer_service.py        Customers, timeline, notes, follow-ups, at-risk list
  inventory_service.py       Parts, stock, purchase orders
  vehicle_service.py, technician_service.py
  permissions.py       Who may do what (the only place roles are defined)
  numbering.py         WO-20261128-0001 / INV/26-27/0001 / PO/26-27/0001 / SKU generation
  auth_service.py      Login, bcrypt password hashing, password policy
  reminder_service.py  Next-service scheduling, who is due, WhatsApp links, reminder log
  user_service.py      Staff accounts, with guard rails (always one active admin)
  audit_service.py     Searching the audit trail
  invoice_pdf.py       Printable invoice PDF
views/                 Streamlit screens: layout and forms only, they call services
utils/
  ui.py                Page guard (login, session timeout, permissions), formatting
  validators.py        Email, phone, VIN, Indian number plates, year
tests/                 pytest suite: services against in-memory SQLite, plus every screen per role
docs/                  Architecture guide, original business-analysis documents, RTO codes
```

See **[docs/ARCHITECTURE.md](docs/ARCHITECTURE.md)** for how a request flows, the layering rules,
and how to add a feature. What's coming next is in **[docs/ROADMAP.md](docs/ROADMAP.md)**.

---

## Configuration

All settings are optional; see [`.env.example`](.env.example).

| Variable | Default | Purpose |
|---|---|---|
| `AUTOSURE_DB` | `autosure.db` | Path of the SQLite database file |
| `COMPANY_NAME` / `_ADDRESS` / `_PHONE` / `_EMAIL` | Easy Ride Auto Service … | Printed on invoices |
| `COMPANY_GSTIN` / `COMPANY_STATE_CODE` | demo GSTIN / `24` (Gujarat) | Your GSTIN; decides CGST+SGST vs IGST |
| `TAX_RATE` | `0.18` | Default GST rate for new parts |
| `INVOICE_PREFIX` / `ORDER_PREFIX` / `PO_PREFIX` | `INV` / `WO` / `PO` | Document number prefixes |
| `AT_RISK_DAYS` | `180` | "Not seen in" threshold for the at-risk list |
| `PAYMENT_TERMS_DAYS` | `30` | Invoice due date |
| `SERVICE_INTERVAL_MONTHS` / `SERVICE_INTERVAL_KM` | `6` / `10000` | Default gap to the next service |
| `REMINDER_WINDOW_DAYS` | `7` | How far ahead "due soon" looks |
| `SESSION_TIMEOUT_MINUTES` | `60` | Idle time before logging out |
| `LOW_STOCK_THRESHOLD` | `10` | Default reorder level for new parts |

---

## Development

```bash
python -m pytest            # 171 tests, about half a minute, no database server needed
ruff check . && ruff format .
```

Services are tested against a fresh in-memory SQLite database per test. `tests/test_pages.py` also
renders every screen as every role with Streamlit's headless `AppTest`, which catches broken
pages without opening a browser.

### Changing the database schema

Schema changes are versioned with [Alembic](https://alembic.sqlalchemy.org/) in `migrations/`:

```bash
# 1. edit database/models.py, then:
alembic revision --autogenerate -m "add next_service_date to vehicles"
# 2. read the generated file in migrations/versions/, then apply it:
alembic upgrade head          # or: python -m database.init_db
```

`tests/test_migrations.py` fails if the models and the migrations ever disagree, so a forgotten
migration is caught in the test run. Databases created before migrations existed are adopted
automatically by `init_db`, which stamps them at the baseline and upgrades with the data kept.
For a real workshop, use `python -m database.init_db --no-demo` to migrate without demo data.

---

## What I learned from building this

Building AutoSure taught me how a real business app is layered: not everything belongs in the UI.

- **Service layer pattern.** Screens call `ServiceOrderService`, `InvoiceService` and so on, so the
  business rules live in one place and can be tested without clicking through the UI.
- **Workflows are rules, not dropdowns.** An order's status moves only along allowed transitions,
  and "invoiced" is reached only by creating an invoice. Putting that in code stopped whole
  categories of bad data.
- **SQLAlchemy ORM.** Models, relationships, and why `Decimal` matters for money (float rounding
  bites you on invoices).
- **Role-based access control.** One permission table drives both the sidebar and the
  service-level checks, such as technicians only updating their own orders.
- **Password security.** bcrypt hashing, and one generic login error so the app doesn't reveal
  which emails exist.
- **Concurrency basics.** Locking a part row while taking stock, and unique constraints plus a
  retry for invoice numbers.
- **Indian business context.** GST on invoices, ₹ formatting, real registration-number formats
  (GJ-01-AB-1234) and Gujarat RTO codes.
- **Reporting & PDFs.** Plotly charts in Streamlit and ReportLab for invoices and reports.

The biggest takeaway: **read the full flow before cutting code**. Fixing permissions in one page
while leaving the shared rules broken would have been worse than one correct change in the
service layer.

---

## License

Licensed under the [Apache License 2.0](LICENSE). Attribution details are in [NOTICE](NOTICE).
