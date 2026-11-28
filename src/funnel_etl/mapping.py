"""Map messy source names to canonical values using the lookup tables in pipeline.yaml.

Matching ignores case and repeated spaces. Programs, channels and statuses are required for the
funnel, so an unknown value rejects the row. Campaigns are optional, so an unknown campaign
falls back to Unattributed and is counted for the data-quality report instead.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from funnel_etl.clean import Reason, RejectRow
from funnel_etl.config import PipelineConfig

UNATTRIBUTED = "Unattributed"

_SLUG_RE = re.compile(r"^([a-z]+)-([a-z-]+)-\d{4}-\d{2}$")  # facebook-data-science-2026-05
_CODE_RE = re.compile(r"^([a-z]+)_[a-z]{3}_([a-z]+)$")  # fb_jan_ds (after lower-casing)


def match_key(value: str | None) -> str:
    """Comparison key: trimmed, lower-case, single spaces. 'Data  Science ' -> 'data science'."""
    return " ".join((value or "").lower().split())


def _index(aliases_by_name: dict[str, list[str]]) -> dict[str, str]:
    """Invert {canonical: [aliases]} into {alias key: canonical}, refusing ambiguous aliases."""
    index: dict[str, str] = {}
    for name, aliases in aliases_by_name.items():
        for alias in aliases:
            key = match_key(alias)
            if index.get(key, name) != name:
                raise ValueError(f"alias {alias!r} maps to both {index[key]!r} and {name!r}")
            index[key] = name
    return index


@dataclass(frozen=True)
class CampaignInfo:
    name: str
    channel: str | None
    program: str | None  # lineage targeted, None for brand and offline campaigns
    is_paid: bool


class NameMapper:
    def __init__(self, config: PipelineConfig) -> None:
        self._programs = _index(config.programs)
        self._channels = _index({name: c.aliases for name, c in config.channels.items()})
        self._paid = {name: c.paid for name, c in config.channels.items()}
        camp = config.campaigns
        self._platforms = _index({name: p.aliases for name, p in camp.platforms.items()})
        self._platform_channel = {name: p.channel for name, p in camp.platforms.items()}
        self._topics = _index({name: t.aliases for name, t in camp.topics.items()})
        self._topic_program = {name: t.program for name, t in camp.topics.items()}
        self._offline = {match_key(name): name for name in camp.offline}
        self._offline_channel = dict(camp.offline)
        self._unattributed = {match_key(v) for v in camp.unattributed}
        self._statuses = {match_key(s): s for s in config.statuses}

    # ------------------------------------------------------------ programs (4.5)

    def program_lineage(self, value: str | None) -> str:
        """'SE', 'Software Eng', 'Full-Stack Software Engineering' -> 'software-engineering'."""
        lineage = self._programs.get(match_key(value))
        if lineage is None:
            raise RejectRow(Reason.UNKNOWN_PROGRAM, f"program not in mapping: {value!r}")
        return lineage

    # ------------------------------------------------------------ channels (4.6)

    def channel(self, value: str | None) -> str:
        """'FB', 'facebook', 'Facebook Ads' -> 'Facebook'."""
        channel = self._channels.get(match_key(value))
        if channel is None:
            raise RejectRow(Reason.UNKNOWN_CHANNEL, f"source not in mapping: {value!r}")
        return channel

    def is_paid_channel(self, channel: str) -> bool:
        return self._paid[channel]

    # ------------------------------------------------------------ campaigns (4.7)

    def campaign(self, value: str | None) -> str | None:
        """Canonical campaign name, 'Unattributed' for blanks, or None when it cannot be matched.

        'facebook-data-science-2026-05', 'FB_Jan_DS' and 'Facebook January - Data Science'
        all become 'Facebook - Data Science', the name used in campaigns.csv.
        """
        key = match_key(value)
        if key in self._unattributed:
            return UNATTRIBUTED
        if key in self._offline:
            return self._offline[key]
        if m := _SLUG_RE.match(key) or _CODE_RE.match(key):
            platform, topic = m.groups()
        elif " - " in key:
            left, topic = key.split(" - ", 1)
            platform = left.split()[0]
        else:
            return None
        platform_name = self._platforms.get(platform)
        topic_name = self._topics.get(topic)
        if platform_name is None or topic_name is None:
            return None
        return f"{platform_name} - {topic_name}"

    def campaign_info(self, name: str) -> CampaignInfo:
        """Channel, program and paid flag for a canonical campaign name (for dim_campaign)."""
        if name == UNATTRIBUTED:
            return CampaignInfo(name, None, None, False)
        if name in self._offline_channel:
            return CampaignInfo(name, self._offline_channel[name], None, False)
        platform, topic = name.split(" - ", 1)
        return CampaignInfo(
            name,
            self._platform_channel[platform],
            self._topic_program[topic],
            True,
        )

    # ------------------------------------------------------------ statuses (4.8)

    def status(self, value: str | None) -> str:
        """'ENROLLED', 'enrolled', 'Enrolled ' -> 'Enrolled'."""
        status = self._statuses.get(match_key(value))
        if status is None:
            raise RejectRow(Reason.INVALID_STATUS, f"status not accepted: {value!r}")
        return status
