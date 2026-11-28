"""Profile the raw source extracts and write a Markdown report of data-quality issues.

The counts in the report are the evidence behind each cleaning rule in the pipeline.
This script only reads the files; it never changes them.

Usage:
    python scripts/profile_data.py --data-dir data/raw --out docs/data_profile.md
"""

from __future__ import annotations

import argparse
import re
from datetime import date, datetime
from pathlib import Path

import pandas as pd

RENAME_DATE = date(2026, 3, 1)

DATE_FORMATS = {
    "yyyy-mm-dd": r"^\d{4}-\d{2}-\d{2}$",
    "dd/mm/yyyy": r"^\d{2}/\d{2}/\d{4}$",
    "dd-mm-yyyy or mm-dd-yyyy": r"^\d{2}-\d{2}-\d{4}$",
    "d Mon yyyy": r"^\d{1,2} [A-Za-z]{3} \d{4}$",
}

CAMPAIGN_FORMATS = {
    "slug (facebook-data-science-2026-05)": r"^[a-z]+(-[a-z]+)*-\d{4}-\d{2}$",
    "code (FB_Jan_DS)": r"^[A-Z]{2}_[A-Z][a-z]{2}_[A-Z]+$",
    "long (Facebook January - Data Science)": r"^[A-Z][A-Za-z]+ [A-Z][a-z]+ - .+$",
}

EMAIL_RE = r"^[^@\s]+@[^@\s]+\.[^@\s]+$"
KENYAN_MOBILE_RE = r"^254[17]\d{8}$"


# --------------------------------------------------------------------------- helpers


def read_csv(path: Path) -> pd.DataFrame:
    """Read every column as text, keeping blanks as empty strings (no silent NaN conversion)."""
    return pd.read_csv(path, dtype=str, keep_default_na=False)


def parse_date(value: str) -> date | None:
    """Best-effort parse used only for profiling. Day-first unless the day is > 12 in position 2."""
    value = value.strip()
    for fmt in ("%Y-%m-%d", "%d/%m/%Y", "%d-%m-%Y", "%m-%d-%Y", "%d %b %Y", "%Y-%m-%d %H:%M:%S"):
        try:
            return datetime.strptime(value, fmt).date()
        except ValueError:
            continue
    return None


def normalise_email(value: str) -> str:
    return value.strip().lower()


def normalise_phone(value: str) -> str:
    """Reduce a phone number to 254XXXXXXXXX where possible; return the digits otherwise."""
    digits = re.sub(r"\D", "", value)
    if digits.startswith("0") and len(digits) == 10:
        digits = "254" + digits[1:]
    elif len(digits) == 9 and digits[0] in "17":
        digits = "254" + digits
    return digits


def classify(series: pd.Series, patterns: dict[str, str]) -> pd.Series:
    """Label each value with the first matching pattern name, or 'blank' / 'other'."""
    labels = pd.Series("other", index=series.index)
    for name, pattern in reversed(patterns.items()):
        labels[series.str.match(pattern)] = name
    labels[series.str.strip() == ""] = "blank"
    return labels


def shape(value: str) -> str:
    """Replace digits with 9 so formats can be counted, e.g. '0703-676-050' -> '9999-999-999'."""
    return re.sub(r"\d", "9", value)


class Report:
    def __init__(self) -> None:
        self.lines: list[str] = []

    def h2(self, text: str) -> None:
        self.lines += ["", f"## {text}", ""]

    def h3(self, text: str) -> None:
        self.lines += ["", f"### {text}", ""]

    def bullet(self, label: str, value: object) -> None:
        if isinstance(value, int):
            value = f"{value:,}"
        self.lines.append(f"- {label}: **{value}**")

    def counts(self, series: pd.Series, header: str, limit: int | None = None) -> None:
        """Value counts as a table, quoting values so whitespace and blanks are visible."""
        vc = series.value_counts()
        if limit:
            vc = vc.head(limit)
        self.lines += [f"| {header} | rows |", "| --- | ---: |"]
        self.lines += [f"| `{v!r}` | {n:,} |" for v, n in vc.items()]
        self.lines.append("")

    def text(self, text: str) -> None:
        self.lines.append(text)

    def render(self) -> str:
        return "\n".join(self.lines).strip() + "\n"


def date_section(report: Report, series: pd.Series, as_of: date, label: str) -> pd.Series:
    """Report formats, ambiguity, unparseable and future values. Returns parsed dates."""
    report.h3(f"{label} formats")
    report.counts(classify(series, DATE_FORMATS), "format")
    dashed = series[series.str.match(DATE_FORMATS["dd-mm-yyyy or mm-dd-yyyy"])]
    first, second = dashed.str[:2].astype(int), dashed.str[3:5].astype(int)
    report.bullet("dashed dates with day first (first part > 12)", int((first > 12).sum()))
    report.bullet("dashed dates with month first (second part > 12)", int((second > 12).sum()))
    report.bullet(
        "dashed dates where both parts <= 12 (read day first)",
        int(((first <= 12) & (second <= 12)).sum()),
    )
    parsed = series.map(parse_date)
    nonblank = series.str.strip() != ""
    report.bullet("non-blank values that do not parse", int((parsed.isna() & nonblank).sum()))
    report.bullet(
        f"values after as-of date {as_of}",
        int(parsed.map(lambda d: d is not None and d > as_of).sum()),
    )
    return parsed


# --------------------------------------------------------------------------- sections


def profile_leads(report: Report, leads: pd.DataFrame, as_of: date) -> None:
    report.h2(f"leads.csv ({len(leads):,} rows)")
    report.bullet("distinct lead_id", leads.lead_id.nunique())

    report.h3("Program names (1.2)")
    report.counts(leads.program_interest, "program_interest")

    report.h3("Source names (1.3)")
    report.counts(leads.source, "source")

    report.h3("Campaign formats (1.4)")
    report.counts(classify(leads.campaign, CAMPAIGN_FORMATS), "format")
    other = leads.campaign[classify(leads.campaign, CAMPAIGN_FORMATS) == "other"]
    report.text("Values that match none of the paid-campaign formats:")
    report.text("")
    report.counts(other, "campaign")

    created = date_section(report, leads.created_date, as_of, "created_date (1.5)")
    updated = leads.updated_at.map(parse_date)
    report.bullet("updated_at before created_date", int((updated < created).sum()))

    report.h3("Emails (1.6)")
    email = leads.email.map(normalise_email)
    has_email = email != ""
    report.bullet("blank email", int((~has_email).sum()))
    report.bullet("email not already lower-case and trimmed", int((leads.email != email).sum()))
    report.bullet(
        "email failing a basic format check", int((has_email & ~email.str.match(EMAIL_RE)).sum())
    )
    dup = email[has_email].value_counts()
    report.bullet("normalised emails used by more than one lead", int((dup > 1).sum()))
    report.bullet("lead rows sharing a normalised email", int(dup[dup > 1].sum()))
    report.bullet("most lead rows for one email", int(dup.max()))
    tags = leads.email.str.extract(r"(\+[^@]*)@")[0].dropna().str.lower()
    report.bullet("emails with a plus tag (name+tag@domain)", len(tags))
    report.bullet("plus tags seen", ", ".join(sorted(set(tags))))
    untagged = email[has_email].str.replace(r"\+[^@]*@", "@", regex=True).value_counts()
    report.bullet(
        "emails used by more than one lead, ignoring plus tags", int((untagged > 1).sum())
    )
    report.bullet(
        "lead rows sharing an email, ignoring plus tags", int(untagged[untagged > 1].sum())
    )

    report.h3("Phones (1.6, 1.7)")
    report.counts(leads.phone.map(shape), "phone shape")
    phone = leads.phone.map(normalise_phone)
    report.bullet("blank phone", int((leads.phone.str.strip() == "").sum()))
    report.bullet(
        "phones not a valid Kenyan mobile after normalising",
        int((~phone.str.match(KENYAN_MOBILE_RE)).sum()),
    )
    no_email_phone = phone[~has_email]
    report.bullet(
        "email-less leads whose phone matches another lead",
        int(
            no_email_phone.isin(phone[has_email]).sum()
            + no_email_phone.duplicated(keep=False).sum()
        ),
    )

    report.h3("Names (1.6)")
    report.bullet("full_name all upper-case", int(leads.full_name.str.isupper().sum()))
    report.bullet("full_name all lower-case", int(leads.full_name.str.islower().sum()))
    report.bullet(
        "full_name with leading/trailing spaces",
        int((leads.full_name != leads.full_name.str.strip()).sum()),
    )


def profile_applications(
    report: Report,
    apps: pd.DataFrame,
    leads: pd.DataFrame,
    payments: pd.DataFrame,
    intakes: pd.DataFrame,
    as_of: date,
) -> None:
    report.h2(f"applications.csv ({len(apps):,} rows)")
    report.bullet("duplicate application_id", int(apps.application_id.duplicated().sum()))

    report.h3("Statuses (1.8)")
    report.counts(apps.status, "status")
    report.text("After trimming and title-casing:")
    report.text("")
    report.counts(apps.status.str.strip().str.title(), "status")

    report.h3("Program names (1.8)")
    report.counts(apps.program, "program")

    report.h3("Links to leads (1.8)")
    known = apps.lead_id.isin(leads.lead_id)
    blank = apps.lead_id.str.strip() == ""
    report.bullet("blank lead_id", int(blank.sum()))
    report.bullet("lead_id not found in leads.csv", int((~known & ~blank).sum()))
    lead_emails = set(leads.email.map(normalise_email)) - {""}
    report.bullet(
        "of those without a matching lead, email found in leads.csv",
        int(apps.email[~known].map(normalise_email).isin(lead_emails).sum()),
    )
    joined = apps[known].merge(leads[["lead_id", "email"]], on="lead_id", suffixes=("", "_lead"))
    mismatch = joined.email.map(normalise_email) != joined.email_lead.map(normalise_email)
    report.bullet("matched lead but different normalised email", int(mismatch.sum()))

    applied = date_section(report, apps.applied_date, as_of, "applied_date (1.8)")
    decided = date_section(report, apps.decision_date, as_of, "decision_date (1.9)")
    report.bullet("blank decision_date", int((apps.decision_date.str.strip() == "").sum()))
    report.bullet("decision_date before applied_date", int((decided < applied).sum()))

    report.h3("Intakes and status consistency (1.9)")
    report.bullet("intake not in intakes.csv", int((~apps.intake.isin(intakes.intake)).sum()))
    status = apps.status.str.strip().str.title()
    net = (
        payments.assign(amount=payments.amount.astype(float)).groupby("application_id").amount.sum()
    )
    has_payment = apps.application_id.isin(payments.application_id)
    report.bullet(
        "Enrolled with no payment row", int(((status == "Enrolled") & ~has_payment).sum())
    )
    for s in ("Applied", "Admitted", "Rejected"):
        report.bullet(f"{s} but has a payment row", int(((status == s) & has_payment).sum()))
    report.bullet(
        "Withdrawn with a refund row",
        int(
            (
                (status == "Withdrawn")
                & apps.application_id.isin(
                    payments.application_id[payments.type.str.lower() == "refund"]
                )
            ).sum()
        ),
    )
    report.bullet(
        "applications with net payments <= 0",
        int((net[net.index.isin(apps.application_id)] <= 0).sum()),
    )

    report.h3("Program rename around 2026-03-01 (1.12)")
    se_like = (
        apps.program.str.strip().str.lower().isin(["software engineering", "software eng", "se"])
    )
    fullstack = apps.program.str.strip() == "Full-Stack Software Engineering"
    before = applied.map(lambda d: d is not None and d < RENAME_DATE)
    report.bullet("old-name variants applied before rename", int((se_like & before).sum()))
    report.bullet("old-name variants applied on/after rename", int((se_like & ~before).sum()))
    report.bullet("Full-Stack applied before rename", int((fullstack & before).sum()))
    report.bullet("Full-Stack applied on/after rename", int((fullstack & ~before).sum()))


def profile_payments(
    report: Report, payments: pd.DataFrame, apps: pd.DataFrame, leads: pd.DataFrame, as_of: date
) -> None:
    report.h2(f"payments.csv ({len(payments):,} rows)")

    report.h3("Currency and type (1.10)")
    report.counts(payments.currency, "currency")
    report.counts(payments.type, "type")

    report.h3("Duplicate transaction IDs (1.10)")
    dup_mask = payments.transaction_id.duplicated(keep=False)
    dups = payments[dup_mask]
    report.bullet("transaction_ids appearing more than once", int(dups.transaction_id.nunique()))
    report.bullet("rows involved", len(dups))
    report.bullet(
        "extra rows that are exact copies of an earlier row", int(payments.duplicated().sum())
    )
    conflicting = dups.groupby("transaction_id").apply(
        lambda g: len(g.drop_duplicates()) > 1, include_groups=False
    )
    report.bullet("transaction_ids whose rows disagree on some field", int(conflicting.sum()))

    report.h3("Links to applications (1.10)")
    blank = payments.application_id.str.strip() == ""
    known = payments.application_id.isin(apps.application_id)
    report.bullet("blank application_id", int(blank.sum()))
    report.bullet("application_id not found in applications.csv", int((~known & ~blank).sum()))
    known_emails = (
        set(apps.email.map(normalise_email)) | set(leads.email.map(normalise_email))
    ) - {""}
    report.bullet(
        "of those, student_email found in leads or applications",
        int(payments.student_email[~known].map(normalise_email).isin(known_emails).sum()),
    )
    report.bullet(
        "student_email not lower-case and trimmed",
        int((payments.student_email != payments.student_email.map(normalise_email)).sum()),
    )

    report.h3("Amounts, refunds and dates (1.10)")
    amount = payments.amount.astype(float)
    kind = payments.type.str.strip().str.lower()
    report.bullet("refunds with a positive amount", int(((kind == "refund") & (amount > 0)).sum()))
    report.bullet(
        "payments with a zero or negative amount", int(((kind == "payment") & (amount <= 0)).sum())
    )
    stats = (
        payments.assign(amount=amount, currency=payments.currency.str.upper(), kind=kind)
        .groupby(["currency", "kind"])
        .amount.describe()[["count", "min", "50%", "max"]]
    )
    report.text("")
    report.text("| currency | type | rows | min | median | max |")
    report.text("| --- | --- | ---: | ---: | ---: | ---: |")
    for (cur, k), row in stats.iterrows():
        values = " | ".join(f"{row[col]:,.2f}" for col in ("min", "50%", "max"))
        report.text(f"| {cur} | {k} | {int(row['count']):,} | {values} |")
    report.text("")
    date_section(report, payments.payment_date, as_of, "payment_date (1.10)")


def profile_campaigns(report: Report, campaigns: pd.DataFrame) -> None:
    report.h2(f"campaigns.csv ({len(campaigns):,} rows)")

    report.h3("Spend text (1.11)")
    report.counts(campaigns.spend.map(lambda v: re.sub(r"[\d,.]+", "N", v)), "spend format")
    report.counts(campaigns.currency, "currency")
    symbol_usd = campaigns.spend.str.contains(r"\$|USD")
    symbol_kes = campaigns.spend.str.contains(r"K[Ss]h|KES")
    report.bullet(
        "blank currency with a USD marker in spend",
        int(((campaigns.currency == "") & symbol_usd).sum()),
    )
    report.bullet(
        "blank currency with a KES marker in spend",
        int(((campaigns.currency == "") & symbol_kes).sum()),
    )
    report.bullet(
        "blank currency with no marker at all",
        int(((campaigns.currency == "") & ~symbol_usd & ~symbol_kes).sum()),
    )
    report.bullet(
        "currency column contradicts the spend marker",
        int(
            ((campaigns.currency == "KES") & symbol_usd).sum()
            + ((campaigns.currency == "USD") & symbol_kes).sum()
        ),
    )

    report.h3("Months (1.11)")
    report.bullet(
        "duplicate campaign + month rows", int(campaigns.duplicated(["campaign", "month"]).sum())
    )
    all_months = pd.period_range(campaigns.month.min(), campaigns.month.max(), freq="M").astype(str)
    report.bullet("month range", f"{all_months[0]} to {all_months[-1]} ({len(all_months)} months)")
    missing = {
        name: sorted(set(all_months) - set(group.month))
        for name, group in campaigns.groupby("campaign")
    }
    gaps = {k: v for k, v in missing.items() if v}
    report.bullet("campaigns with at least one missing month", f"{len(gaps)} of {len(missing)}")
    report.bullet("campaign-months missing in total", sum(len(v) for v in gaps.values()))
    report.text("")
    report.text("| campaign | missing months |")
    report.text("| --- | --- |")
    for name, months in sorted(gaps.items()):
        report.text(f"| {name} | {', '.join(months)} |")


def profile_reference(
    report: Report, data_dir: Path, fees: pd.DataFrame, intakes: pd.DataFrame
) -> None:
    report.h2("Reference tables (1.12)")
    for path in sorted(data_dir.glob("*.csv")):
        if b"\r\n" in path.read_bytes():
            report.bullet(f"{path.name} line endings", "CRLF (Windows)")
    report.text("")
    report.text("program_fees.csv:")
    report.text("")
    report.text("| program | effective_from | fee_kes |")
    report.text("| --- | --- | ---: |")
    for row in fees.itertuples():
        report.text(f"| {row.program} | {row.effective_from} | {int(row.fee_kes):,} |")
    report.text("")
    report.bullet(
        "intakes", ", ".join(f"{r.intake} (starts {r.start_date})" for r in intakes.itertuples())
    )


# --------------------------------------------------------------------------- main


def build_report(data_dir: Path, as_of: date) -> str:
    leads = read_csv(data_dir / "leads.csv")
    apps = read_csv(data_dir / "applications.csv")
    payments = read_csv(data_dir / "payments.csv")
    campaigns = read_csv(data_dir / "campaigns.csv")
    fees = read_csv(data_dir / "program_fees.csv")
    intakes = read_csv(data_dir / "intakes.csv")

    report = Report()
    report.text("# Source data profile")
    report.text("")
    report.text(
        f"Generated by `scripts/profile_data.py` from `{data_dir.as_posix()}` "
        f"with as-of date {as_of}. Numbers in brackets refer to items in `TODO.md`. "
        "Values in tables are shown quoted so stray spaces and blanks are visible."
    )
    profile_leads(report, leads, as_of)
    profile_applications(report, apps, leads, payments, intakes, as_of)
    profile_payments(report, payments, apps, leads, as_of)
    profile_campaigns(report, campaigns)
    profile_reference(report, data_dir, fees, intakes)
    return report.render()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--data-dir", type=Path, default=Path("data/raw"))
    parser.add_argument("--out", type=Path, default=Path("docs/data_profile.md"))
    parser.add_argument("--as-of", type=date.fromisoformat, default=date(2026, 11, 20))
    args = parser.parse_args()

    args.out.write_text(build_report(args.data_dir, args.as_of))
    print(f"Wrote {args.out}")


if __name__ == "__main__":
    main()
