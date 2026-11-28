"""Indian GST rules used by invoices: CGST/SGST vs IGST, GSTIN format, amount in words."""

import re
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal

import config
from database.models import ZERO, ServiceOrder, money

# 2-digit state code, PAN (5 letters, 4 digits, 1 letter), entity number, "Z", check character.
# ponytail: format check only; the check-digit algorithm can be added if bad GSTINs slip through.
_GSTIN = re.compile(r"^\d{2}[A-Z]{5}\d{4}[A-Z][1-9A-Z]Z[0-9A-Z]$")


def validate_gstin(gstin: str | None) -> tuple[bool, str]:
    if not gstin:
        return True, "GSTIN is optional"
    if not _GSTIN.match(gstin.strip().upper()):
        return False, "GSTIN must be 15 characters, like 24ABCDE1234F1Z5"
    return True, "Valid GSTIN"


def place_of_supply(customer_gstin: str | None) -> str:
    """GST state code of the buyer: from their GSTIN, else the shop's own state.

    ponytail: walk-in (no GSTIN) customers are treated as local, which fits a single
    workshop. Add a customer state field if out-of-state retail billing ever matters.
    """
    return customer_gstin.strip()[:2] if customer_gstin else config.app_config.COMPANY_STATE_CODE


@dataclass
class TaxBreakdown:
    subtotal: Decimal
    discount: Decimal
    taxable: Decimal
    cgst: Decimal
    sgst: Decimal
    igst: Decimal
    place_of_supply: str
    tax_by_rate: dict[Decimal, Decimal] = field(default_factory=dict)  # 0.18 -> GST amount

    @property
    def total_tax(self) -> Decimal:
        return self.cgst + self.sgst + self.igst

    @property
    def total(self) -> Decimal:
        return self.taxable + self.total_tax

    @property
    def interstate(self) -> bool:
        return self.igst > 0


def compute_tax(
    order: ServiceOrder, customer_gstin: str | None = None, discount: Decimal | float = 0
) -> TaxBreakdown:
    """GST for an order. The discount lowers the taxable value of every line proportionally."""
    lines = [(money(i.labor_cost), Decimal(str(i.gst_rate))) for i in order.service_items]
    lines += [(money(p.total_price), Decimal(str(p.gst_rate))) for p in order.order_parts]
    subtotal = sum((amount for amount, _ in lines), ZERO)
    discount = money(discount)
    factor = (subtotal - discount) / subtotal if subtotal else Decimal(0)

    by_rate: dict[Decimal, Decimal] = defaultdict(Decimal)
    for amount, rate in lines:
        by_rate[rate] += amount * factor * rate
    by_rate = {rate: money(tax) for rate, tax in sorted(by_rate.items()) if tax}
    tax = sum(by_rate.values(), ZERO)

    state = place_of_supply(customer_gstin)
    if state == config.app_config.COMPANY_STATE_CODE:
        cgst = money(tax / 2)
        cgst_sgst_igst = (cgst, tax - cgst, ZERO)
    else:
        cgst_sgst_igst = (ZERO, ZERO, tax)
    return TaxBreakdown(subtotal, discount, subtotal - discount, *cgst_sgst_igst, state, by_rate)


def financial_year(day: date | None = None) -> str:
    """Indian financial year (April-March) as '26-27'."""
    day = day or date.today()
    start = day.year if day.month >= 4 else day.year - 1
    return f"{start % 100:02d}-{(start + 1) % 100:02d}"


_ONES = [
    "Zero",
    "One",
    "Two",
    "Three",
    "Four",
    "Five",
    "Six",
    "Seven",
    "Eight",
    "Nine",
    "Ten",
    "Eleven",
    "Twelve",
    "Thirteen",
    "Fourteen",
    "Fifteen",
    "Sixteen",
    "Seventeen",
    "Eighteen",
    "Nineteen",
]
_TENS = ["_", "_", "Twenty", "Thirty", "Forty", "Fifty", "Sixty", "Seventy", "Eighty", "Ninety"]


def _words(n: int) -> str:
    """Integer to words in the Indian system (thousand, lakh, crore)."""
    if n < 20:
        return _ONES[n]
    if n < 100:
        return _TENS[n // 10] + ("" if n % 10 == 0 else " " + _ONES[n % 10])
    for size, name in ((10**7, "Crore"), (10**5, "Lakh"), (1000, "Thousand"), (100, "Hundred")):
        if n >= size:
            rest = n % size
            return f"{_words(n // size)} {name}" + (f" {_words(rest)}" if rest else "")
    raise AssertionError("unreachable")


def amount_in_words(amount: Decimal) -> str:
    """Decimal('1416.50') -> 'Rupees One Thousand Four Hundred Sixteen and Fifty Paise Only'."""
    rupees, paise = divmod(int(money(amount) * 100), 100)
    text = f"Rupees {_words(rupees)}"
    if paise:
        text += f" and {_words(paise)} Paise"
    return text + " Only"
