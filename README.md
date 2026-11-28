# AutoSure

[![Python](https://img.shields.io/badge/Python-3.11%2B-blue?logo=python&logoColor=white)](https://www.python.org/)
[![Streamlit](https://img.shields.io/badge/Streamlit-1.40%2B-FF4B4B?logo=streamlit&logoColor=white)](https://streamlit.io/)
[![SQLAlchemy](https://img.shields.io/badge/SQLAlchemy-2.0-red)](https://www.sqlalchemy.org/)
[![Tests](https://img.shields.io/badge/tests-93%20passing-success)](tests/)
[![License](https://img.shields.io/badge/License-Apache%202.0-blue.svg)](LICENSE)

Workshop management for Indian garages: customers, vehicles, work orders, parts inventory,
GST invoicing with PDF export, payments and reports. Built with **Streamlit** and
**SQLAlchemy**, and runs on **SQLite** (zero setup) or **PostgreSQL**.

---

## Features

| Area | What it does |
|---|---|
| **Work orders** | Book a vehicle in with services from the catalogue, assign a technician, and move it through a fixed workflow (pending → in progress → completed → invoiced). Parts taken from stock are tracked on each order. |
| **Invoices** | One click from a completed order, with GST and discount. Record cash, UPI, card or cheque payments (partial payments supported) and download a printable PDF. |
| **Inventory** | Parts with auto-generated SKUs (`BRK-004`), stock adjustments with reasons, low-stock alerts, and stock value at cost and retail. |
| **Customers & vehicles** | Standard, Premium and Business customers. Indian registration numbers (`GJ-01-AB-1234`) and VINs are validated, and each vehicle keeps its service history. |
| **Reports** | Revenue, daily collections, work-order mix, customers and stock for 7, 30 or 90 days or 12 months, plus a PDF summary. |
| **Roles** | Admin, Manager, Technician and Cashier each see only their own pages. Technicians can only update orders assigned to them. |

### Work order workflow

| From | Can move to |
|---|---|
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
python -m database.init_db    # create tables + demo data (safe to re-run)
streamlit run app.py          # http://localhost:8501
```

### Demo logins

| Role | Email | Password | Sees |
|---|---|---|---|
| Admin | admin@carservice.com | Admin@123 | Everything |
| Manager | manager@carservice.com | Manager@123 | Everything except user admin |
| Cashier | cashier@carservice.com | Cashier@123 | Invoices, customer lookup, work orders (read-only) |
| Technician | tech1@carservice.com … tech5 | Tech@123 | Their own work orders, stock (read-only) |

### Using PostgreSQL

Create a database, then point the app at it in `.env` (copy `.env.example`):

```env
DATABASE_URL=postgresql://postgres:your_password@localhost:5432/autosure
```

Then run `python -m database.init_db` again.

---

## Project structure

```
app.py                 Entry point and router: login, then a sidebar with only the role's pages
config.py              Settings from environment variables / .env
database/
  connection.py        Engine + get_session() (SQLite or PostgreSQL)
  models.py            ORM models and allowed values (Role, OrderStatus, …), the schema's source of truth
  init_db.py           Creates tables and loads demo data
services/              Business rules: no Streamlit here, fully unit-tested
  service_order_service.py   Work orders, status workflow, parts and stock
  invoice_service.py         Invoices, GST, discounts, payments, cancellation
  customer_service.py, vehicle_service.py, inventory_service.py, technician_service.py
  permissions.py       Who may do what (the only place roles are defined)
  numbering.py         WO-20261128-0001 / INV-… / SKU generation
  auth_service.py      Login and bcrypt password hashing
  invoice_pdf.py       Printable invoice PDF
views/                 Streamlit screens: layout and forms only, they call services
utils/
  ui.py                Page guard (login, session timeout, permissions), formatting
  validators.py        Email, phone, VIN, Indian number plates, year
tests/                 pytest suite: services against in-memory SQLite, plus every screen per role
docs/                  Architecture guide, original business-analysis documents, RTO codes
```

See **[docs/ARCHITECTURE.md](docs/ARCHITECTURE.md)** for how a request flows, the layering rules,
and how to add a feature.

---

## Configuration

All settings are optional; see [`.env.example`](.env.example).

| Variable | Default | Purpose |
|---|---|---|
| `DATABASE_URL` | `sqlite:///autosure.db` | Any SQLAlchemy URL |
| `COMPANY_NAME` / `_ADDRESS` / `_PHONE` / `_EMAIL` | Easy Ride Auto Service … | Printed on invoices |
| `TAX_RATE` / `TAX_NAME` | `0.18` / `GST` | Default tax on invoices |
| `INVOICE_PREFIX` / `ORDER_PREFIX` | `INV` / `WO` | Document number prefixes |
| `PAYMENT_TERMS_DAYS` | `30` | Invoice due date |
| `SESSION_TIMEOUT_MINUTES` | `60` | Idle time before logging out |
| `LOW_STOCK_THRESHOLD` | `10` | Default reorder level for new parts |

---

## Development

```bash
python -m pytest            # 93 tests, about a minute, no database server needed
ruff check . && ruff format .
```

Services are tested against a fresh in-memory SQLite database per test. `tests/test_pages.py` also
renders every screen as every role with Streamlit's headless `AppTest`, which catches broken
pages without opening a browser.

> **Upgrading an existing database:** this version adds unique constraints (licence plates) and
> widens a few columns. `init_db` only creates missing tables. For an old demo database, delete it
> (or drop the PostgreSQL tables) and run `python -m database.init_db` again.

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
