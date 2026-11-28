"""Application settings, read once from environment variables (or a local .env file)."""

import os
from decimal import Decimal

from dotenv import load_dotenv

load_dotenv()


def _database_url() -> str:
    """DATABASE_URL wins. Otherwise use DB_* parts for PostgreSQL, else a local SQLite file."""
    if url := os.getenv("DATABASE_URL"):
        return url
    if os.getenv("DB_HOST"):
        return (
            f"postgresql://{os.getenv('DB_USER', 'postgres')}:{os.getenv('DB_PASSWORD', '')}"
            f"@{os.getenv('DB_HOST')}:{os.getenv('DB_PORT', '5432')}/{os.getenv('DB_NAME', 'autosure')}"
        )
    return "sqlite:///autosure.db"


class Config:
    APP_NAME = os.getenv("APP_NAME", "AutoSure")
    APP_VERSION = os.getenv("APP_VERSION", "1.1.0")

    DATABASE_URL = _database_url()

    COMPANY_NAME = os.getenv("COMPANY_NAME", "Easy Ride Auto Service")
    COMPANY_ADDRESS = os.getenv("COMPANY_ADDRESS", "Gujarat, India")
    COMPANY_PHONE = os.getenv("COMPANY_PHONE", "+91 98765 43210")
    COMPANY_EMAIL = os.getenv("COMPANY_EMAIL", "info@easyride.com")

    TAX_RATE = Decimal(os.getenv("TAX_RATE", "0.18"))  # 18% GST
    TAX_NAME = os.getenv("TAX_NAME", "GST")
    CURRENCY_SYMBOL = os.getenv("CURRENCY_SYMBOL", "₹")

    INVOICE_PREFIX = os.getenv("INVOICE_PREFIX", "INV")
    ORDER_PREFIX = os.getenv("ORDER_PREFIX", "WO")
    PAYMENT_TERMS_DAYS = int(os.getenv("PAYMENT_TERMS_DAYS", "30"))

    # Service reminders: default interval after a service, and how far ahead "due soon" looks.
    SERVICE_INTERVAL_MONTHS = int(os.getenv("SERVICE_INTERVAL_MONTHS", "6"))
    SERVICE_INTERVAL_KM = int(os.getenv("SERVICE_INTERVAL_KM", "10000"))
    REMINDER_WINDOW_DAYS = int(os.getenv("REMINDER_WINDOW_DAYS", "7"))

    SESSION_TIMEOUT_MINUTES = int(os.getenv("SESSION_TIMEOUT_MINUTES", "60"))
    DEFAULT_REORDER_LEVEL = int(os.getenv("LOW_STOCK_THRESHOLD", "10"))

    # Inventory category -> SKU prefix (e.g. "Brakes" -> "BRK-001").
    CATEGORY_CODE_MAP = {
        "Electrical": "ELC",
        "Exterior": "EXT",
        "Filters": "FLT",
        "Brakes": "BRK",
        "Ignition": "IGN",
        "Fluids": "OIL",
    }
    INVENTORY_CATEGORIES = list(CATEGORY_CODE_MAP)


app_config = Config()
