from datetime import date, datetime
from decimal import Decimal
from pathlib import Path

import pytest

from funnel_etl.clean import (
    Reason,
    RejectRow,
    check_not_future,
    normalise_email,
    normalise_phone,
    parse_date,
    parse_spend,
    parse_timestamp,
)

# ---------------------------------------------------------------- email


@pytest.mark.parametrize(
    "raw, expected",
    [
        ("rose.omondi85@mailbox.example", "rose.omondi85@mailbox.example"),
        ("Stella.kariuki7@Webmail.example", "stella.kariuki7@webmail.example"),
        ("  HASSAN.MUGO1@WEBMAIL.EXAMPLE ", "hassan.mugo1@webmail.example"),
        ("brian.langat+ads@mailbox.example", "brian.langat@mailbox.example"),  # plus tags
        ("Isaac.Rotich+FB@Mailbox.example", "isaac.rotich@mailbox.example"),
        ("a+b+c@x.example", "a@x.example"),
        ("", None),
        ("   ", None),
        (None, None),
    ],
)
def test_normalise_email(raw, expected):
    assert normalise_email(raw) == expected


@pytest.mark.parametrize(
    "raw", ["not-an-email", "a@b", "two@@at.example", "sp ace@x.example", "+ads@x.example"]
)
def test_invalid_email_is_rejected(raw):
    with pytest.raises(RejectRow) as err:
        normalise_email(raw)
    assert err.value.reason == Reason.INVALID_EMAIL


# ---------------------------------------------------------------- phone


@pytest.mark.parametrize(
    "raw, expected",
    [
        ("+254 700 637171", "+254700637171"),  # every shape seen in leads.csv
        ("254773740024", "+254773740024"),
        ("+254773740024", "+254773740024"),
        ("0703676050", "+254703676050"),
        ("0703-676-050", "+254703676050"),
        ("0109 428 614", "+254109428614"),  # 01x numbers are mobiles too
        ("712345678", "+254712345678"),  # missing leading zero
        ("", None),
        (None, None),
    ],
)
def test_normalise_phone(raw, expected):
    assert normalise_phone(raw) == expected


@pytest.mark.parametrize("raw", ["12345", "0201234567", "+1 415 555 0100", "phone"])
def test_unreadable_phone_becomes_none_not_reject(raw):
    assert normalise_phone(raw) is None


# ---------------------------------------------------------------- dates


@pytest.mark.parametrize(
    "raw, expected",
    [
        ("2025-12-01", date(2025, 12, 1)),
        ("01/12/2025", date(2025, 12, 1)),  # day first
        ("20/12/2025", date(2025, 12, 20)),
        ("12-19-2025", date(2025, 12, 19)),  # second number > 12: month first
        ("05-11-2026", date(2026, 11, 5)),  # both <= 12: day first
        ("25-12-2025", date(2025, 12, 25)),
        ("1 Dec 2025", date(2025, 12, 1)),
        ("21 Dec 2025", date(2025, 12, 21)),
        ("3 March 2026", date(2026, 3, 3)),
        (" 2026-01-12 ", date(2026, 1, 12)),
        ("", None),
        (None, None),
    ],
)
def test_parse_date(raw, expected):
    assert parse_date(raw) == expected


@pytest.mark.parametrize(
    "raw", ["31/02/2026", "2026-13-01", "13-13-2026", "yesterday", "2026/01/12"]
)
def test_bad_date_is_rejected(raw):
    with pytest.raises(RejectRow) as err:
        parse_date(raw)
    assert err.value.reason == Reason.BAD_DATE


def test_parse_timestamp():
    assert parse_timestamp("2025-12-03 20:02:52") == datetime(2025, 12, 3, 20, 2, 52)
    assert parse_timestamp("") is None
    with pytest.raises(RejectRow):
        parse_timestamp("03/12/2025 20:02")


def test_future_date_is_rejected_but_today_is_allowed():
    as_of = date(2026, 11, 20)

    assert check_not_future(date(2026, 11, 20), as_of, "applied_date") == date(2026, 11, 20)
    assert check_not_future(None, as_of, "decision_date") is None
    with pytest.raises(RejectRow) as err:
        check_not_future(date(2026, 11, 21), as_of, "applied_date")
    assert err.value.reason == Reason.FUTURE_DATE
    assert "applied_date" in err.value.detail


# ---------------------------------------------------------------- spend text


@pytest.mark.parametrize(
    "raw, expected",
    [
        ("Ksh 50,500", (Decimal("50500"), "KES")),
        ("KSh. 21,000", (Decimal("21000"), "KES")),
        ("KES 16,000", (Decimal("16000"), "KES")),
        ("$405", (Decimal("405"), "USD")),
        ("USD 340", (Decimal("340"), "USD")),
        ("15000", (Decimal("15000"), None)),
        (" $1,250.50 ", (Decimal("1250.50"), "USD")),
    ],
)
def test_parse_spend(raw, expected):
    assert parse_spend(raw) == expected


@pytest.mark.parametrize("raw", ["", "about 5k", "EUR 100", "Ksh -500"])
def test_unreadable_spend_is_rejected(raw):
    with pytest.raises(RejectRow):
        parse_spend(raw)


def test_every_reason_code_is_documented_in_the_readme():
    readme = (Path(__file__).resolve().parents[1] / "README.md").read_text()

    missing = [code.value for code in Reason if f"`{code.value}`" not in readme]
    assert missing == []
