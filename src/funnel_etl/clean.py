"""Cleaning rules for single values. Pure functions with no database access, so each rule is
easy to unit test.

Convention: a blank value returns None (missing is not an error by itself; the caller decides
whether the field is required). A value that cannot be repaired raises RejectRow with a reason
code, and the transform step quarantines the row in ops.rejects.
"""

from __future__ import annotations

import re
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from enum import StrEnum


class Reason(StrEnum):
    """Reason codes written to ops.rejects. Documented in the README."""

    INVALID_EMAIL = "INVALID_EMAIL"
    BAD_DATE = "BAD_DATE"
    FUTURE_DATE = "FUTURE_DATE"
    UNKNOWN_PROGRAM = "UNKNOWN_PROGRAM"
    UNKNOWN_CHANNEL = "UNKNOWN_CHANNEL"
    INVALID_STATUS = "INVALID_STATUS"
    MISSING_VALUE = "MISSING_VALUE"
    NO_CONTACT = "NO_CONTACT"
    DUPLICATE_KEY = "DUPLICATE_KEY"
    INVALID_INTAKE = "INVALID_INTAKE"
    BAD_AMOUNT = "BAD_AMOUNT"
    DUPLICATE_ROW = "DUPLICATE_ROW"
    INVALID_TYPE = "INVALID_TYPE"
    UNKNOWN_CURRENCY = "UNKNOWN_CURRENCY"
    CURRENCY_CONFLICT = "CURRENCY_CONFLICT"
    UNKNOWN_STUDENT = "UNKNOWN_STUDENT"
    UNKNOWN_CAMPAIGN = "UNKNOWN_CAMPAIGN"
    CHANNEL_MISMATCH = "CHANNEL_MISMATCH"


class RejectRow(ValueError):
    """Raised by a rule when a row must be quarantined. Carries the reason code."""

    def __init__(self, reason: Reason, detail: str) -> None:
        super().__init__(f"{reason}: {detail}")
        self.reason = reason
        self.detail = detail


def _blank(value: str | None) -> bool:
    return value is None or value.strip() == ""


def required(value: str | None, field: str) -> str:
    """Trimmed value, or reject the row when a required field is blank."""
    if _blank(value):
        raise RejectRow(Reason.MISSING_VALUE, f"{field} is blank")
    return value.strip()


# ---------------------------------------------------------------- names (4.9)


def normalise_name(value: str | None) -> str | None:
    """Single spaces and title case: '  MARY   WANJIKU ' -> 'Mary Wanjiku'."""
    if _blank(value):
        return None
    return " ".join(value.split()).title()


# ---------------------------------------------------------------- amounts


def parse_amount(value: str | None, field: str) -> Decimal:
    """Parse a plain number such as '200000', '387.60' or '-50,000'. Blank or text is rejected."""
    text = required(value, field).replace(",", "")
    try:
        amount = Decimal(text)
    except InvalidOperation:
        raise RejectRow(Reason.BAD_AMOUNT, f"{field} is not a number: {value!r}") from None
    if not amount.is_finite():
        raise RejectRow(Reason.BAD_AMOUNT, f"{field} is not a number: {value!r}")
    return amount


# ---------------------------------------------------------------- email (4.1)

_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[a-z]{2,}$")
_PLUS_TAG_RE = re.compile(r"\+[^@]*(?=@)")


def normalise_email(value: str | None) -> str | None:
    """Trim, lower-case and drop a '+tag' from the local part.

    ' Brian.Langat+ads@Mailbox.example' -> 'brian.langat@mailbox.example'. Tags such as +ads,
    +fb, +web and +promo mark the campaign a person signed up through; they reach the same
    inbox, so they must not split one person into several.
    """
    if _blank(value):
        return None
    email = _PLUS_TAG_RE.sub("", value.strip().lower())
    if not _EMAIL_RE.match(email):
        raise RejectRow(Reason.INVALID_EMAIL, f"not an email address: {value!r}")
    return email


# ---------------------------------------------------------------- phone (4.2)

_KENYAN_MOBILE_RE = re.compile(r"^254[17]\d{8}$")


def normalise_phone(value: str | None) -> str | None:
    """Return a Kenyan mobile number as E.164 (+2547XXXXXXXX or +2541XXXXXXXX).

    Accepts '+254 700 637171', '254773740024', '0703-676-050', '0109 428 614' and '712345678'.
    A number that cannot be read returns None rather than rejecting the row: the person can
    still be identified by email.
    """
    if _blank(value):
        return None
    digits = re.sub(r"\D", "", value)
    if len(digits) == 10 and digits.startswith("0"):
        digits = "254" + digits[1:]
    elif len(digits) == 9:
        digits = "254" + digits
    return "+" + digits if _KENYAN_MOBILE_RE.match(digits) else None


# ---------------------------------------------------------------- dates (4.3, 4.4)

_ISO_RE = re.compile(r"^(\d{4})-(\d{2})-(\d{2})$")
_SLASH_RE = re.compile(r"^(\d{1,2})/(\d{1,2})/(\d{4})$")
_DASH_RE = re.compile(r"^(\d{1,2})-(\d{1,2})-(\d{4})$")
_TEXT_FORMATS = ("%d %b %Y", "%d %B %Y")


def _make_date(year: str, month: str, day: str, original: str) -> date:
    try:
        return date(int(year), int(month), int(day))
    except ValueError:
        raise RejectRow(Reason.BAD_DATE, f"not a real date: {original!r}") from None


def parse_date(value: str | None) -> date | None:
    """Parse the date formats found in the extracts.

    Rules (from the data notes): non-ISO dates are day first. The one exception is
    'NN-NN-YYYY' where the second number is above 12: that can only be month-day-year.
    """
    if _blank(value):
        return None
    text = value.strip()
    if m := _ISO_RE.match(text):
        year, month, day = m.groups()
        return _make_date(year, month, day, value)
    if m := _SLASH_RE.match(text):
        day, month, year = m.groups()
        return _make_date(year, month, day, value)
    if m := _DASH_RE.match(text):
        first, second, year = m.groups()
        if int(second) > 12:
            return _make_date(year, first, second, value)  # MM-DD-YYYY
        return _make_date(year, second, first, value)  # DD-MM-YYYY
    for fmt in _TEXT_FORMATS:
        try:
            return datetime.strptime(text, fmt).date()
        except ValueError:
            continue
    raise RejectRow(Reason.BAD_DATE, f"unrecognised date format: {value!r}")


def parse_timestamp(value: str | None) -> datetime | None:
    """Parse 'YYYY-MM-DD HH:MM:SS' (the only timestamp format in the extracts)."""
    if _blank(value):
        return None
    try:
        return datetime.strptime(value.strip(), "%Y-%m-%d %H:%M:%S")
    except ValueError:
        raise RejectRow(Reason.BAD_DATE, f"unrecognised timestamp: {value!r}") from None


def check_not_future(value: date | None, as_of: date, field: str) -> date | None:
    """Reject a date after the business 'today'. Events cannot happen in the future."""
    if value is not None and value > as_of:
        raise RejectRow(Reason.FUTURE_DATE, f"{field} {value} is after {as_of}")
    return value


# ---------------------------------------------------------------- spend text (4.14)

_SPEND_RE = re.compile(r"^(usd|kes|ksh\.?|\$)?\s*(\d[\d,]*(?:\.\d+)?)$")
_SPEND_MARKERS = {"usd": "USD", "$": "USD", "kes": "KES", "ksh": "KES", "ksh.": "KES"}


def parse_spend(value: str | None) -> tuple[Decimal, str | None]:
    """Read spend typed as text. Returns (amount, currency from the marker or None).

    'Ksh 50,500' -> (50500, 'KES'), 'KSh. 21,000' -> (21000, 'KES'), '$405' -> (405, 'USD'),
    'USD 340' -> (340, 'USD'), '15000' -> (15000, None).
    """
    text = required(value, "spend").lower()
    match = _SPEND_RE.match(text)
    if not match:
        raise RejectRow(Reason.BAD_AMOUNT, f"spend is not an amount: {value!r}")
    marker, number = match.groups()
    return Decimal(number.replace(",", "")), _SPEND_MARKERS.get(marker) if marker else None
