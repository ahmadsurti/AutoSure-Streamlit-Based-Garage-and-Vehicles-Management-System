"""Shared Streamlit helpers: the page guard, formatting and friendly errors."""

import logging
import time
from pathlib import Path

import streamlit as st

import config
from database.audit import set_actor
from database.connection import get_session
from database.models import CustomerType, OrderStatus, User
from services.permissions import accessible_pages, can_access_page

log = logging.getLogger("autosure")

CUSTOMER_TYPE_LABELS = {
    CustomerType.REGULAR: "Standard",
    CustomerType.VIP: "Premium",
    CustomerType.WHOLESALE: "Business",
}
CUSTOMER_TYPE_HELP = (
    "Business: wholesale pricing · Premium: VIP benefits · Standard: regular pricing"
)

STATUS_ICONS = {
    OrderStatus.ESTIMATE: "📝",
    OrderStatus.DECLINED: "👎",
    OrderStatus.PENDING: "⏳",
    OrderStatus.IN_PROGRESS: "🔧",
    OrderStatus.WAITING_PARTS: "📦",
    OrderStatus.COMPLETED: "✅",
    OrderStatus.INVOICED: "📄",
    OrderStatus.CANCELLED: "❌",
}

# Every screen. Keys match services.permissions.PAGE_PERMISSIONS; app.py registers
# only the ones the logged-in role may open.
PAGES = {
    "dashboard": {"file": "views/dashboard.py", "title": "Dashboard", "icon": "📊"},
    "customers": {"file": "views/customers.py", "title": "Customers", "icon": "👥"},
    "vehicles": {"file": "views/vehicles.py", "title": "Vehicles", "icon": "🚗"},
    "service_orders": {"file": "views/work_orders.py", "title": "Work Orders", "icon": "🔧"},
    "reminders": {"file": "views/reminders.py", "title": "Reminders", "icon": "🔔"},
    "inventory": {"file": "views/inventory.py", "title": "Inventory", "icon": "📦"},
    "invoices": {"file": "views/invoices.py", "title": "Invoices", "icon": "🧾"},
    "reports": {"file": "views/reports.py", "title": "Reports", "icon": "📈"},
    "users": {"file": "views/users.py", "title": "Users", "icon": "🔐"},
    "audit": {"file": "views/audit.py", "title": "Audit Log", "icon": "📜"},
    "account": {"file": "views/account.py", "title": "My Account", "icon": "👤"},
}
STYLESHEET = Path(__file__).parent.parent / "static" / "styles.css"


def apply_theme() -> None:
    """Page layout and the custom stylesheet. Called once per run from app.py."""
    st.set_page_config(page_title="AutoSure", page_icon="🔧", layout="wide")
    if STYLESHEET.exists():
        st.markdown(
            f"<style>{STYLESHEET.read_text(encoding='utf-8')}</style>", unsafe_allow_html=True
        )


def require_page(page: str) -> dict:
    """Stop rendering unless someone is logged in, active, and allowed to see `page`.

    Returns the logged-in user dict.
    """
    user = st.session_state.get("user")
    if not user:
        st.warning("🔒 Please log in first.")
        st.stop()

    timeout = config.app_config.SESSION_TIMEOUT_MINUTES * 60
    now = time.time()
    if now - st.session_state.get("last_activity", now) > timeout:
        st.session_state.clear()
        st.warning("Your session expired. Please refresh the page to log in again.")
        st.stop()
    st.session_state["last_activity"] = now

    # Re-read the account every run, so deactivation or a role change takes effect at once.
    with get_session() as db:
        account = db.get(User, user["id"])
        if not account or not account.is_active:
            st.session_state.clear()
            st.error("Your account has been deactivated. Contact your administrator.")
            st.stop()
        user = st.session_state["user"] = {
            **user,
            "role": account.role,
            "full_name": account.full_name,
            "technician_id": account.technician_id,
        }
    set_actor(user["id"])  # every change made on this page run is audited under this user

    with st.sidebar:
        st.markdown(f"**{user['full_name']}**  \n{user['role'].title()}")
        if st.button("🚪 Log out", use_container_width=True):
            st.session_state.clear()
            st.rerun()
        st.caption(f"{config.app_config.COMPANY_NAME} · v{config.app_config.APP_VERSION}")

    if not can_access_page(user["role"], page):
        allowed = ", ".join(PAGES[p]["title"] for p in accessible_pages(user["role"]))
        st.error(f"🚫 You don't have permission to view this page. You can open: {allowed}.")
        st.stop()
    return user


def money(value) -> str:
    return f"{config.app_config.CURRENCY_SYMBOL}{float(value or 0):,.2f}"


def plural(count: int, word: str) -> str:
    """plural(1, "part") -> "1 part"; plural(3, "part") -> "3 parts"."""
    return f"{count} {word}{'' if count == 1 else 's'}"


def status_label(status: str) -> str:
    return f"{STATUS_ICONS.get(status, '•')} {status.replace('_', ' ')}"


def show_result(ok, message: str) -> bool:
    """Show a service's (result, message) outcome. Returns whether it succeeded.

    Successes use a toast, which stays visible even when the page reruns right after.
    """
    if ok:
        st.toast(message, icon="✅")
    else:
        st.error(message)
    return bool(ok)


def show_unexpected_error(exc: Exception) -> None:
    """Log the full traceback for developers; show users a plain message only."""
    log.exception("Unexpected error")
    st.error(f"Something went wrong: {exc.__class__.__name__}. The details were logged.")
