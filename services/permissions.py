"""Who may do what. The ONLY place roles and permissions are defined."""

from database.models import Role

ALL = "all"
SELF_SERVICE = "self_service"  # every logged-in user: change own password, etc.

ROLE_PERMISSIONS: dict[str, set[str]] = {
    # Admins can do everything, including "manage_users" and "view_audit".
    Role.ADMIN: {ALL},
    Role.MANAGER: {
        "customers",
        "vehicles",
        "orders",
        "inventory",
        "invoices",
        "reports",
        "reminders",
        SELF_SERVICE,
    },
    # Technicians see orders and stock, and may only update orders assigned to them.
    Role.TECHNICIAN: {"view_orders", "update_own_orders", "view_inventory", SELF_SERVICE},
    # Cashiers run the front desk: billing, customer lookup and service reminders.
    Role.CASHIER: {"invoices", "view_orders", "view_customers", "reminders", SELF_SERVICE},
}

# A page is visible if the role has ANY of the listed permissions. Order = sidebar order.
PAGE_PERMISSIONS: dict[str, set[str]] = {
    "dashboard": {"orders", "view_orders", "reports"},
    "customers": {"customers", "view_customers"},
    "vehicles": {"vehicles"},
    "service_orders": {"orders", "view_orders"},
    "reminders": {"reminders"},
    "inventory": {"inventory", "view_inventory"},
    "invoices": {"invoices"},
    "reports": {"reports"},
    "users": {"manage_users"},
    "audit": {"view_audit"},
    "account": {SELF_SERVICE},
}


def has_permission(role: str | None, permission: str) -> bool:
    perms = ROLE_PERMISSIONS.get(role or "", set())
    return ALL in perms or permission in perms


def can_access_page(role: str | None, page: str) -> bool:
    return any(has_permission(role, p) for p in PAGE_PERMISSIONS.get(page, ()))


def accessible_pages(role: str | None) -> list[str]:
    return [page for page in PAGE_PERMISSIONS if can_access_page(role, page)]
