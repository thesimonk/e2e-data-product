"""Identity resolution: decide which person each lead and application belongs to.

Rule: a person is identified by normalised email, and by normalised phone only when no email
is known. Steps, in order:

1. A lead with no email borrows the email of an application linked to it by lead_id.
2. A lead still without email joins the person who owns its phone, but only when exactly one
   emailed person has that phone. A phone shared by several people is not enough to merge.
3. Otherwise the lead is 'email:<email>' or 'phone:<phone>'.
4. An application linked to a lead belongs to that lead's person; otherwise to its own email.

The result is an identity_key on every lead and application and one row per person.
"""

from __future__ import annotations

import hashlib
import hmac

import pandas as pd

PEOPLE_COLUMNS = ["identity_key", "email", "phone", "full_name"]


def person_token(identity_key: str, key: str) -> str:
    """Keyed pseudonym for a person: HMAC-SHA256 of their identity key.

    Analysts see this instead of names, emails and phones. Unlike a plain hash it cannot be
    reversed by hashing a list of known emails, because that also needs the secret key.
    The same person always gets the same token, so counts and joins still work.
    """
    return hmac.new(key.encode(), identity_key.encode(), hashlib.sha256).hexdigest()


def email_key(email: str) -> str:
    return f"email:{email}"


def phone_key(phone: str) -> str:
    return f"phone:{phone}"


def resolve_identities(
    leads: pd.DataFrame, applications: pd.DataFrame
) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    """Return (leads, applications, people) with identity_key set on leads and applications."""
    leads = leads.copy()
    applications = applications.copy()

    # 1. email borrowed from a linked application
    app_email_by_lead = (
        applications.dropna(subset=["lead_id", "email"]).groupby("lead_id")["email"].first()
    )
    effective_email = leads["email"].fillna(leads["lead_id"].map(app_email_by_lead))

    # 2. phone owned by exactly one emailed person
    owners = (
        pd.DataFrame({"phone": leads["phone"], "email": effective_email})
        .dropna()
        .drop_duplicates()
        .groupby("phone")["email"]
        .agg(list)
    )
    sole_owner = owners[owners.map(len) == 1].map(lambda emails: emails[0])
    effective_email = effective_email.fillna(leads["phone"].map(sole_owner))

    # 3. identity key per lead
    leads["identity_key"] = [
        email_key(e) if pd.notna(e) else phone_key(p)
        for e, p in zip(effective_email, leads["phone"], strict=True)
    ]

    # 4. applications follow their lead, else their own email
    identity_by_lead = leads.set_index("lead_id")["identity_key"]
    applications["identity_key"] = [
        identity_by_lead[lead_id] if matched else email_key(email)
        for lead_id, matched, email in zip(
            applications["lead_id"],
            applications["lead_matched"],
            applications["email"],
            strict=True,
        )
    ]

    people = _build_people(leads, effective_email, applications)
    return leads, applications, people


def _build_people(
    leads: pd.DataFrame, effective_email: pd.Series, applications: pd.DataFrame
) -> pd.DataFrame:
    """One row per identity. Phone and name come from the person's most recently updated lead."""
    from_leads = (
        leads.assign(person_email=effective_email)
        .sort_values("updated_at")
        .groupby("identity_key")
        .agg(
            email=("person_email", "last"),
            phone=("phone", "last"),
            full_name=("full_name", "last"),
        )
        .reset_index()
    )
    from_apps = (
        applications.loc[~applications["identity_key"].isin(from_leads["identity_key"])]
        .groupby("identity_key")
        .agg(email=("email", "first"))
        .reset_index()
        .assign(phone=None, full_name=None)
    )
    people = pd.concat([from_leads, from_apps], ignore_index=True)[PEOPLE_COLUMNS]
    return people.astype(object).where(people.notna(), None)
