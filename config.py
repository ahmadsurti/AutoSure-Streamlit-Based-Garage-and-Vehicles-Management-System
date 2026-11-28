"""Application settings, read once from environment variables (or a local .env file)."""

import os
from decimal import Decimal

from dotenv import load_dotenv

load_dotenv()


class Config:
    APP_NAME = os.getenv("APP_NAME", "AutoSure")
    APP_VERSION = os.getenv("APP_VERSION", "1.1.0")

    # ponytail: SQLite only (one shop, one file). A hosted DB (e.g. Supabase) is a client-time change.
    DB_PATH = os.getenv("AUTOSURE_DB", "autosure.db")
    DATABASE_URL = f"sqlite:///{DB_PATH}"

    COMPANY_NAME = os.getenv("COMPANY_NAME", "Easy Ride Auto Service")
    COMPANY_ADDRESS = os.getenv("COMPANY_ADDRESS", "Gujarat, India")
    COMPANY_PHONE = os.getenv("COMPANY_PHONE", "+91 98765 43210")
    COMPANY_EMAIL = os.getenv("COMPANY_EMAIL", "info@easyride.com")

    COMPANY_GSTIN = os.getenv("COMPANY_GSTIN", "24AAACE1234F1Z5")  # demo value
    COMPANY_STATE_CODE = os.getenv("COMPANY_STATE_CODE", "24")  # GST state code, 24 = Gujarat

    TAX_RATE = Decimal(os.getenv("TAX_RATE", "0.18"))  # default GST rate for new parts/services
    CURRENCY_SYMBOL = os.getenv("CURRENCY_SYMBOL", "₹")

    INVOICE_PREFIX = os.getenv("INVOICE_PREFIX", "INV")
    ORDER_PREFIX = os.getenv("ORDER_PREFIX", "WO")
    PO_PREFIX = os.getenv("PO_PREFIX", "PO")
    PAYMENT_TERMS_DAYS = int(os.getenv("PAYMENT_TERMS_DAYS", "30"))

    # Service reminders: default interval after a service, and how far ahead "due soon" looks.
    SERVICE_INTERVAL_MONTHS = int(os.getenv("SERVICE_INTERVAL_MONTHS", "6"))
    SERVICE_INTERVAL_KM = int(os.getenv("SERVICE_INTERVAL_KM", "10000"))
    REMINDER_WINDOW_DAYS = int(os.getenv("REMINDER_WINDOW_DAYS", "7"))

    AT_RISK_DAYS = int(os.getenv("AT_RISK_DAYS", "180"))  # "not seen in 6 months"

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
