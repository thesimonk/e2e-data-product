"""Revenue: collected versus outstanding fees per intake, in KES. Finance and admin only.

Definitions match sql/queries/q3_revenue_vs_expected_by_intake.sql and docs/user_guide.md.
"""

from __future__ import annotations

import plotly.graph_objects as go
from dash import html

from funnel_app.charts import COLOURS, empty, figure, kes, kpi, number, pct, table
from funnel_app.data import DataAccess, Filters


def render(data: DataAccess, filters: Filters) -> html.Div:
    by_intake = data.revenue_by_intake(filters)
    cash = data.cash_by_month(filters)
    if by_intake.empty or by_intake["collected_kes"].abs().sum() == 0:
        return empty()

    expected = by_intake["expected_kes"].sum()
    from_enrolled = by_intake["collected_from_enrolled_kes"].sum()
    outstanding = by_intake["outstanding_kes"].sum()
    tiles = [
        kpi("Expected fees (enrolled students)", kes(expected)),
        kpi("Collected, net of refunds", kes(by_intake["collected_kes"].sum())),
        kpi("Outstanding", kes(outstanding)),
        kpi("Collected from enrolled students", pct(from_enrolled, expected)),
    ]
    if filters.date_from or filters.date_to:
        tiles.append(kpi("Collected in the selected dates", kes(cash["net_kes"].sum())))

    bars = go.Figure(
        [
            go.Bar(
                name="Collected from enrolled students",
                x=by_intake["intake_code"],
                y=by_intake["collected_from_enrolled_kes"],
                marker_color=COLOURS["collected"],
            ),
            go.Bar(
                name="Outstanding",
                x=by_intake["intake_code"],
                y=by_intake["outstanding_kes"],
                marker_color=COLOURS["outstanding"],
            ),
            go.Bar(
                name="Kept from students who withdrew",
                x=by_intake["intake_code"],
                y=by_intake["kept_from_withdrawals_kes"],
                marker_color=COLOURS["kept"],
            ),
        ]
    )
    bars.update_layout(
        barmode="stack",
        xaxis_title="Intake",
        yaxis_title="KES",
        yaxis_tickformat=",.0f",
        hovermode="x unified",
    )

    charts = [figure(bars, "Collected versus outstanding fees by intake (KES)")]
    if not cash.empty:
        monthly = go.Figure(
            [
                go.Bar(
                    name="Payments",
                    x=cash["month_start"],
                    y=cash["paid_kes"],
                    marker_color=COLOURS["collected"],
                ),
                go.Bar(
                    name="Refunds",
                    x=cash["month_start"],
                    y=cash["refunded_kes"],
                    marker_color="#c62828",
                ),
                go.Scatter(
                    name="Net collected",
                    x=cash["month_start"],
                    y=cash["net_kes"],
                    mode="lines+markers",
                    line={"color": "#1f2933"},
                ),
            ]
        )
        monthly.update_layout(
            barmode="relative",
            xaxis_title="Month",
            yaxis_title="KES",
            yaxis_tickformat=",.0f",
            hovermode="x unified",
        )
        charts.append(figure(monthly, "Cash received per month: payments and refunds (KES)"))

    rows = [
        {
            "intake": r.intake_code,
            "enrolled": number(r.enrolled),
            "expected": f"{r.expected_kes:,.0f}",
            "collected": f"{r.collected_kes:,.0f}",
            "withdrawn": f"{r.kept_from_withdrawals_kes:,.0f}",
            "outstanding": f"{r.outstanding_kes:,.0f}",
            "rate": pct(r.collected_from_enrolled_kes, r.expected_kes),
        }
        for r in by_intake.itertuples()
    ]
    notes = [
        "Expected fees are the full fee for every Enrolled student, at the price for the program "
        "name they applied under: Software Engineering 200,000 KES before the 1 March 2026 "
        "rename, Full-Stack Software Engineering 210,000 KES after it.",
        "Collected is payments minus refunds. It can be more than expected because students who "
        "withdrew may keep part of what they paid with us (grey).",
        "Outstanding ignores differences under 5 KES, which come from converting US dollar "
        "payments at 129 KES per dollar.",
        "The date range changes only the monthly cash chart and the 'collected in the selected "
        "dates' figure; the intake totals are always to date.",
    ]
    return html.Div(
        [
            html.Div(tiles, className="kpis"),
            *charts,
            table(
                "By intake (KES)",
                rows,
                [
                    ("intake", "Intake"),
                    ("enrolled", "Enrolled"),
                    ("expected", "Expected"),
                    ("collected", "Collected (net)"),
                    ("withdrawn", "Of which from withdrawals"),
                    ("outstanding", "Outstanding"),
                    ("rate", "Collected from enrolled"),
                ],
            ),
            *[html.P(n, className="note") for n in notes],
        ]
    )
