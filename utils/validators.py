"""Input validators. Each returns (ok, message)."""

import re
from datetime import date

_EMAIL = re.compile(r"^[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}$")
_VIN = re.compile(r"^[A-HJ-NPR-Z0-9]{17}$")  # 17 chars, never I, O or Q
# Indian registration: state (GJ), RTO code (01), optional series (AB), number (1234).
_PLATE = re.compile(r"^([A-Z]{2})(\d{1,2})([A-Z]{0,3})(\d{1,4})$")
GUJARAT_RTO_CODES = range(1, 39)  # GJ-01 .. GJ-38 (see docs/gujarat_rto_codes.md)


def normalize_plate(plate: str) -> str:
    """'gj-01 ab 1234' -> 'GJ01AB1234'."""
    return re.sub(r"[\s-]", "", plate).upper()


def validate_email(email: str) -> tuple[bool, str]:
    if not email or not _EMAIL.match(email.strip()):
        return False, "Invalid email format"
    return True, "Valid email"


def validate_phone(phone: str) -> tuple[bool, str]:
    digits = re.sub(r"\D", "", phone or "")
    if not 10 <= len(digits) <= 15:
        return False, "Phone number must have 10 to 15 digits"
    return True, "Valid phone number"


def validate_vin(vin: str) -> tuple[bool, str]:
    if not vin:
        return True, "VIN is optional"
    vin = vin.strip().upper()
    if len(vin) != 17:
        return False, "VIN must be exactly 17 characters"
    if not _VIN.match(vin):
        return False, "VIN may only contain letters and digits, and never I, O or Q"
    return True, "Valid VIN"


def validate_license_plate(plate: str) -> tuple[bool, str]:
    """Indian registration numbers, e.g. GJ01AB1234 (spaces and dashes are allowed)."""
    if not plate:
        return True, "License plate is optional"
    match = _PLATE.match(normalize_plate(plate))
    if not match:
        return False, "Use the format GJ-01-AB-1234 (state, RTO code, series, number)"
    state, rto, _series, number = match.groups()
    if state == "GJ" and int(rto) not in GUJARAT_RTO_CODES:
        return False, f"GJ-{int(rto):02d} is not a Gujarat RTO code (valid: 01-38)"
    if int(number) == 0:
        return False, "Registration number cannot be 0000"
    return True, "Valid license plate"


def validate_year(year: int | None) -> tuple[bool, str]:
    if year is None:
        return True, "Year is optional"
    if not 1900 <= year <= date.today().year + 1:
        return False, f"Year must be between 1900 and {date.today().year + 1}"
    return True, "Valid year"
