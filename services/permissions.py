"""Who may do what. The ONLY place roles and permissions are defined."""

from database.models import Role

ALL = "all"

ROLE_PERMISSIONS: dict[str, set[str]] = {
    Role.ADMIN: {ALL},
    Role.MANAGER: {"customers", "vehicles", "orders", "inventory", "invoices", "reports"},
    # Technicians see orders and stock, and may only update orders assigned to them.
    Role.TECHNICIAN: {"view_orders", "update_own_orders", "view_inventory"},
    # Cashiers handle billing and can look customers up, but not edit them.
    Role.CASHIER: {"invoices", "view_orders", "view_customers"},
}

# A page is visible if the role has ANY of the listed permissions.
PAGE_PERMISSIONS: dict[str, set[str]] = {
    "dashboard": {"orders", "view_orders", "reports"},
    "customers": {"customers", "view_customers"},
    "vehicles": {"vehicles"},
    "service_orders": {"orders", "view_orders"},
    "inventory": {"inventory", "view_inventory"},
    "invoices": {"invoices"},
    "reports": {"reports"},
}


def has_permission(role: str | None, permission: str) -> bool:
    perms = ROLE_PERMISSIONS.get(role or "", set())
    return ALL in perms or permission in perms


def can_access_page(role: str | None, page: str) -> bool:
    return any(has_permission(role, p) for p in PAGE_PERMISSIONS.get(page, ()))


def accessible_pages(role: str | None) -> list[str]:
    return [page for page in PAGE_PERMISSIONS if can_access_page(role, page)]
