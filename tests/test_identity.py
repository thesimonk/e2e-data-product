from datetime import datetime

import pandas as pd

from funnel_etl.identity import resolve_identities


def leads_frame(rows):
    return pd.DataFrame(
        rows, columns=["lead_id", "email", "phone", "full_name", "updated_at"]
    ).astype(object)


def apps_frame(rows):
    return pd.DataFrame(rows, columns=["application_id", "lead_id", "lead_matched", "email"])


T1, T2 = datetime(2026, 1, 1), datetime(2026, 2, 1)
NO_APPS = apps_frame([])


def keys(df):
    return dict(zip(df.iloc[:, 0], df["identity_key"], strict=True))


def test_duplicate_leads_with_one_email_are_one_person_with_latest_details():
    leads, _, people = resolve_identities(
        leads_frame(
            [
                ["L-1", "ann@x.example", "+254700000001", "Ann Old", T1],
                ["L-2", "ann@x.example", "+254700000002", "Ann New", T2],
            ]
        ),
        NO_APPS,
    )

    assert set(leads["identity_key"]) == {"email:ann@x.example"}
    assert people.to_dict("records") == [
        {
            "identity_key": "email:ann@x.example",
            "email": "ann@x.example",
            "phone": "+254700000002",
            "full_name": "Ann New",
        }
    ]


def test_lead_without_email_borrows_email_from_linked_application():
    leads, apps, people = resolve_identities(
        leads_frame([["L-1", None, "+254700000001", "Bob", T1]]),
        apps_frame([["APP-1", "L-1", True, "bob@x.example"]]),
    )

    assert keys(leads) == {"L-1": "email:bob@x.example"}
    assert keys(apps) == {"APP-1": "email:bob@x.example"}
    assert people.iloc[0]["phone"] == "+254700000001"


def test_lead_without_email_joins_the_only_person_with_that_phone():
    leads, _, people = resolve_identities(
        leads_frame(
            [
                ["L-1", "cy@x.example", "+254700000001", "Cy", T1],
                ["L-2", None, "+254700000001", "Cy", T2],
            ]
        ),
        NO_APPS,
    )

    assert keys(leads) == {"L-1": "email:cy@x.example", "L-2": "email:cy@x.example"}
    assert len(people) == 1


def test_shared_phone_does_not_merge_and_stays_a_phone_identity():
    leads, _, people = resolve_identities(
        leads_frame(
            [
                ["L-1", "dee@x.example", "+254700000009", "Dee", T1],
                ["L-2", "eve@x.example", "+254700000009", "Eve", T1],
                ["L-3", None, "+254700000009", "Unknown", T2],
            ]
        ),
        NO_APPS,
    )

    assert keys(leads)["L-3"] == "phone:+254700000009"
    phone_person = people.set_index("identity_key").loc["phone:+254700000009"]
    assert phone_person["email"] is None


def test_application_follows_its_lead_or_falls_back_to_own_email():
    _, apps, people = resolve_identities(
        leads_frame([["L-1", "fay@x.example", "+254700000001", "Fay", T1]]),
        apps_frame(
            [
                ["APP-1", "L-1", True, "fay@x.example"],
                ["APP-2", "L-404", False, "gus@x.example"],  # unknown lead id
            ]
        ),
    )

    assert keys(apps) == {"APP-1": "email:fay@x.example", "APP-2": "email:gus@x.example"}
    applicant_only = people.set_index("identity_key").loc["email:gus@x.example"]
    assert applicant_only["phone"] is None
    assert applicant_only["full_name"] is None
