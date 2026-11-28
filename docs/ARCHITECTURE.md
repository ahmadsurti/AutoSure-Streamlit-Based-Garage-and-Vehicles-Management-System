# Architecture

A short guide for anyone changing this code. Read the [README](../README.md) first.

## Layers

```
views/*.py   ──calls──▶   services/*.py   ──uses──▶   database/models.py   ──▶  SQLite / PostgreSQL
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
   timeout and the role.
3. The user picks a row; the form offers only `orders.allowed_next_statuses(order)`.
4. On submit, `ServiceOrderService.update_status(order_id, "completed", diagnosis, actor=user)`:
   - checks the actor may change this order (`_check_can_update`)
   - checks `ALLOWED_TRANSITIONS`
   - sets `completed_at`, recalculates totals, commits
5. The view shows the message as a toast and reruns.

## Adding a feature (example: a "Parts returned" note on orders)

1. **Model:** add the column in `database/models.py`.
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

- No migrations tool yet. `init_db` uses `create_all`, which creates missing tables but doesn't
  alter existing ones. Alembic is the next step once real data must survive schema changes.
- Users are created by the seed script only; there is no user-management screen yet.
