"""Data quality: what the latest run checked and what it set aside.

Shows counts only. Rejected rows contain names, emails and phone numbers; they stay in
ops.rejects for the data team.
"""

from __future__ import annotations

from dash import html

from funnel_app.charts import kpi, number, table
from funnel_app.data import DataAccess, Filters

REASONS = {
    "DUPLICATE_ROW": "Exact repeat of an earlier row (for example the same payment twice)",
    "DUPLICATE_KEY": "Same id as an earlier row but different details; needs a look",
    "UNKNOWN_STUDENT": "Payment that matches no application or student email",
    "MISSING_VALUE": "A required field was blank",
    "NO_CONTACT": "No usable email or phone, so the person cannot be identified",
    "INVALID_EMAIL": "Email is not a valid address",
    "BAD_DATE": "Date that could not be read",
    "FUTURE_DATE": "Date after the reporting date",
    "UNKNOWN_PROGRAM": "Program name not recognised",
    "UNKNOWN_CHANNEL": "Lead source not recognised",
    "INVALID_STATUS": "Application status not recognised",
    "INVALID_INTAKE": "Intake not in the intake list",
    "BAD_AMOUNT": "Amount is not a number, or has the wrong sign",
    "INVALID_TYPE": "Payment type is not payment or refund",
    "UNKNOWN_CURRENCY": "Currency with no exchange rate",
    "CURRENCY_CONFLICT": "Currency column and spend text disagree",
    "UNKNOWN_CAMPAIGN": "Spend for an unknown campaign",
    "CHANNEL_MISMATCH": "Spend row whose channel does not match its campaign",
}


def render(data: DataAccess, filters: Filters) -> html.Div:
    checks = data.quality_checks()
    rejects = data.rejects_summary()
    failed = checks[~checks["passed"]]
    tiles = html.Div(
        [
            kpi("Checks run in the latest run", number(len(checks))),
            kpi("Critical checks failed", number((failed["severity"] == "critical").sum())),
            kpi("Warnings", number((failed["severity"] == "warning").sum())),
            kpi("Rows set aside (rejected)", number(rejects["rows_rejected"].sum())),
        ],
        className="kpis",
    )
    check_rows = [
        {
            "status": "FAILED" if r.severity == "critical" else "Warning",
            "check": r.description or r.check_name,
            "observed": f"{r.observed:g}",
        }
        for r in failed.itertuples()
    ] or [{"status": "All passed", "check": "", "observed": ""}]
    reject_rows = [
        {
            "source": r.source_name,
            "reason": REASONS.get(r.reason_code, r.reason_code),
            "code": r.reason_code,
            "rows": number(r.rows_rejected),
        }
        for r in rejects.itertuples()
    ] or [{"source": "None", "reason": "", "code": "", "rows": "0"}]
    guidance = [
        "If a number looks wrong: check the banner at the top. If the latest run failed, the "
        "numbers are from the last successful refresh.",
        "Warnings are known gaps in the source files (for example months with no marketing "
        "spend); the numbers are still loaded. Rejected rows are not in any number on this "
        "dashboard.",
        "Ask the data team with the view, filters and number you are looking at. They can trace "
        "any figure back to the source file and row.",
    ]
    return html.Div(
        [
            tiles,
            table(
                "Checks that did not pass (latest run)",
                check_rows,
                [("status", "Status"), ("check", "What was checked"), ("observed", "Found")],
            ),
            table(
                "Rows set aside by the latest successful run",
                reject_rows,
                [
                    ("source", "Source file"),
                    ("reason", "Reason"),
                    ("code", "Code"),
                    ("rows", "Rows"),
                ],
            ),
            *[html.P(g, className="note") for g in guidance],
        ]
    )
