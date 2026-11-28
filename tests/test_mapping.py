from pathlib import Path

import pytest

from funnel_etl.clean import Reason, RejectRow
from funnel_etl.config import load_config
from funnel_etl.mapping import UNATTRIBUTED, NameMapper, _index, match_key

REPO_CONFIG = Path(__file__).resolve().parents[1] / "config" / "pipeline.yaml"


@pytest.fixture(scope="module")
def mapper():
    return NameMapper(load_config(REPO_CONFIG))


def test_match_key_ignores_case_and_spaces():
    assert match_key("  Data   Science ") == "data science"
    assert match_key(None) == ""


def test_ambiguous_alias_is_refused():
    with pytest.raises(ValueError, match="maps to both"):
        _index({"a": ["X"], "b": ["x"]})


# ---------------------------------------------------------------- programs


@pytest.mark.parametrize(
    "raw, lineage",
    [
        ("Software Engineering", "software-engineering"),
        ("Full-Stack Software Engineering", "software-engineering"),  # renamed, same lineage
        ("software engineering", "software-engineering"),
        ("Software Eng", "software-engineering"),
        ("SE", "software-engineering"),
        ("Data Science ", "data-science"),
        ("DS", "data-science"),
        ("CYBER", "cybersecurity"),
        ("Cyber Security", "cybersecurity"),
        ("UX Design", "uiux-design"),
        ("ui/ux design", "uiux-design"),
    ],
)
def test_program_lineage(mapper, raw, lineage):
    assert mapper.program_lineage(raw) == lineage


def test_unknown_program_is_rejected(mapper):
    with pytest.raises(RejectRow) as err:
        mapper.program_lineage("Underwater Basket Weaving")
    assert err.value.reason == Reason.UNKNOWN_PROGRAM


# ---------------------------------------------------------------- channels


@pytest.mark.parametrize(
    "raw, channel",
    [
        ("FB", "Facebook"),
        ("facebook", "Facebook"),
        ("Facebook Ads", "Facebook"),
        ("google", "Google Ads"),
        ("IG", "Instagram"),
        ("LI", "LinkedIn"),
        ("Tik Tok", "TikTok"),
        ("Organic", "Organic"),
        ("WhatsApp", "WhatsApp"),
    ],
)
def test_channel(mapper, raw, channel):
    assert mapper.channel(raw) == channel


def test_paid_channels(mapper):
    assert mapper.is_paid_channel("Facebook")
    assert not mapper.is_paid_channel("Referral")


def test_unknown_channel_is_rejected(mapper):
    with pytest.raises(RejectRow) as err:
        mapper.channel("Carrier pigeon")
    assert err.value.reason == Reason.UNKNOWN_CHANNEL


# ---------------------------------------------------------------- campaigns


@pytest.mark.parametrize(
    "raw, name",
    [
        ("facebook-data-science-2026-05", "Facebook - Data Science"),
        ("googleads-software-engineering-2026-10", "Google - Software Engineering"),
        ("tiktok-uiux-design-2026-01", "TikTok - UI/UX Design"),
        ("FB_Jan_DS", "Facebook - Data Science"),
        ("TT_Dec_UX", "TikTok - UI/UX Design"),
        ("GA_Mar_BRAND", "Google - Brand Awareness"),
        ("LI_Oct_CS", "LinkedIn - Cybersecurity"),
        ("Facebook October - Software Engineering", "Facebook - Software Engineering"),
        ("Instagram April - Brand Awareness", "Instagram - Brand Awareness"),
        ("Facebook - Data Science", "Facebook - Data Science"),  # campaigns.csv form
        ("Referral Program", "Referral Program"),
        ("open day westlands", "Open Day Westlands"),
        ("", UNATTRIBUTED),
        ("N/A", UNATTRIBUTED),
        (None, UNATTRIBUTED),
    ],
)
def test_campaign(mapper, raw, name):
    assert mapper.campaign(raw) == name


@pytest.mark.parametrize("raw", ["Summer Promo", "myspace-data-science-2026-01", "FB_Jan_XYZ"])
def test_unmatched_campaign_returns_none(mapper, raw):
    assert mapper.campaign(raw) is None


def test_campaign_info(mapper):
    paid = mapper.campaign_info("Google - Data Science")
    assert (paid.channel, paid.program, paid.is_paid) == ("Google Ads", "data-science", True)
    brand = mapper.campaign_info("TikTok - Brand Awareness")
    assert (brand.channel, brand.program) == ("TikTok", None)
    offline = mapper.campaign_info("Career Fair UoN")
    assert (offline.channel, offline.is_paid) == ("Events", False)
    assert mapper.campaign_info(UNATTRIBUTED).channel is None


# ---------------------------------------------------------------- statuses


@pytest.mark.parametrize("raw", ["Enrolled", "ENROLLED", "enrolled", "Enrolled "])
def test_status(mapper, raw):
    assert mapper.status(raw) == "Enrolled"


def test_invalid_status_is_rejected(mapper):
    with pytest.raises(RejectRow) as err:
        mapper.status("Deferred")
    assert err.value.reason == Reason.INVALID_STATUS
