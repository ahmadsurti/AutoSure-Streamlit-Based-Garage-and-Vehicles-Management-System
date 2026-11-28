# Architecture

A short guide for anyone changing this code. Read the [README](../README.md) first.

## Layers

```
views/*.py   ──calls──▶   services/*.py   ──uses──▶   database/models.py   ──▶  SQLite (autosure.db)
(Streamlit:               (business rules:            (tables, relationships,
 layout, forms,            validation, workflow,        allowed values)
 messages)                 stock, money, permissions)
```

| Layer | Owns | Must not |
|---|---|---|
| `views/` | What the user sees: forms, tables, buttons, messages | Query the database directly or decide business rules |
| `services/` | Every rule: validation, status workflow, stock, totals, permissions | Import Streamlit |
| `database/models.py` | Schema and the allowed values (`OrderStatus`, `Role`, …) | Contain workflow logic |
| `utils/ui.py` | The page guard and display helpers shared by views | Contain business rules |

The test: if a rule would still matter in a mobile app or a REST API, it belongs in `services/`.
This is also what makes a future move to a real CRM backend (or Salesforce) straightforward: the
services translate almost one-to-one into API endpoints or Apex classes.

## Conventions

- **Services return `(result, message)`.** `result` is the object (or `True`) on success, and
  `None`/`False` on failure, with `message` saying why. Views show it with `show_result(...)`.
- **Money is always `Decimal`.** Use `money(x)` from `database/models.py` to convert. Never use floats.
- **One session per page run:** `with get_session() as db:` wraps the page body and always closes.
- **Allowed values live in `StrEnum`s** in `models.py`. Compare with `OrderStatus.COMPLETED`, not
  `"completed"`.
- **Permissions:** `services/permissions.py` is the only place roles are defined. `app.py` uses it
  to build the sidebar, `require_page()` re-checks it on every screen, and services check it for
  row-level rules (technicians may only update their own orders).

## Request flow: "Mark work order as completed"

1. `app.py` sees a logged-in user and registers only their pages with `st.navigation`.
2. `views/work_orders.py` calls `require_page("service_orders")`, which checks login, the idle
   timeout and the role. It also re-reads the account (so a deactivation takes effect at once)
   and calls `set_actor(user_id)` so the change below is audited under this user.
3. The user picks a row; the form offers only `orders.allowed_next_statuses(order)`.
4. On submit, `ServiceOrderService.update_status(order_id, "completed", diagnosis, actor=user)`:
   - checks the actor may change this order (`_check_can_update`)
   - checks `ALLOWED_TRANSITIONS`
   - sets `completed_at`, recalculates totals, commits
5. During the commit, the audit hook in `database/audit.py` writes
   `{"status": ["in_progress", "completed"], ...}` to `audit_log`, in the same transaction.
6. The view shows the message as a toast and reruns.

## Key design decisions

- **An estimate is a work order in the `estimate` status**, not a separate subsystem. It reuses
  the lines, totals, numbering and screens; the only difference is that its parts don't touch
  stock until approval (`estimate → pending` takes every part atomically, or none).
- **Stock changes are one conditional SQL `UPDATE`** (`stock = stock - n WHERE stock >= n`), so
  two people can never sell the last unit twice, without row locks.
- **GST is computed per line** at the rate copied onto the line when it was added
  (`gst_rate` on `ServiceItem`/`OrderPart`), so later catalogue changes never rewrite old bills.
  The split (CGST+SGST vs IGST) depends on the buyer's GSTIN state vs `COMPANY_STATE_CODE`.
- **Notes and follow-ups share one table** (`customer_activities`, `kind = note | task`); the
  customer timeline is assembled from existing relationships rather than stored separately.

## Audit trail

`database/audit.py` listens to SQLAlchemy's `after_flush` event and writes one `audit_log` row per
created, updated or deleted record of the models in `AUDITED`, inside the same transaction. A
rolled-back change therefore leaves no audit row. Updates store `{field: [old, new]}`; timestamps
are ignored and `password_hash` is redacted. The acting user comes from a context variable set by
`set_actor()`: `require_page()` sets it per page run, `app.py` clears it at the start of every run,
and `AuthService` sets it for login events. **New models are not audited until you add them to
`AUDITED`.**

## Migrations

`database/models.py` is the source of truth; `migrations/versions/` records every schema change.
Constraint names follow the naming convention on `Base.metadata`, so migrations can alter or drop
them later. After changing a model, run
`alembic revision --autogenerate -m "..."`, review the file, and commit it with the model change.
`tests/test_migrations.py` checks that upgrading an empty database produces exactly the models'
schema, that downgrade and upgrade both work, and that a database with linked rows upgrades intact.

**SQLite specifics.** SQLite can't `ALTER` most things, so Alembic rebuilds the table (copy, drop,
rename). That's refused if foreign keys are enforced and other rows point at the table, so
`migrations/env.py` migrates on its own connection with foreign-key checks off. `make_engine()`
also takes over `BEGIN` from Python's sqlite3 driver, so every transaction (schema changes
included) is atomic: a failed migration rolls back completely instead of leaving half-applied
tables.

## Adding a feature (example: a "Parts returned" note on orders)

1. **Model:** add the column in `database/models.py`, then
   `alembic revision --autogenerate -m "add parts returned note"`.
2. **Service:** add a method in `services/service_order_service.py` that validates the input and
   returns `(result, message)`.
3. **Test:** add a test in `tests/test_service_orders.py` using the `db` and `shop` fixtures.
4. **View:** add the form in `views/work_orders.py` and call the service.
5. **Permissions:** if it is a new kind of action, add a permission in `services/permissions.py`.
6. Run `python -m pytest`. `tests/test_pages.py` renders every screen as every role.

## Adding a screen

1. Create `views/<name>.py` that starts with `user = require_page("<name>")`.
2. Register it in `PAGES` in `utils/ui.py`.
3. Add `"<name>": {...permissions...}` to `PAGE_PERMISSIONS` in `services/permissions.py`.

## Known limits

- The audit log grows forever. Add an archive or cleanup job once it gets large.
- There's no "forgot password" email flow: an admin resets passwords from the Users screen.
