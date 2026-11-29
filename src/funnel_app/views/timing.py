"""Time to convert: days from first lead to application to first payment, by program.

Definitions match sql/queries/q4_time_to_convert_by_program.sql and docs/user_guide.md.
"""

from __future__ import annotations

import plotly.graph_objects as go
from dash import html

from funnel_app.charts import empty, figure, kpi, number, table
from funnel_app.data import DataAccess, Filters

STEPS = ["Lead to application", "Application to first payment", "Lead to first payment"]


def render(data: DataAccess, filters: Filters) -> html.Div:
    df = data.timing(filters)
    if df.empty or df["people"].sum() == 0:
        return empty()

    charts = []
    for step in STEPS:
        rows = df[df["step"] == step]
        fig = go.Figure(
            [
                go.Bar(
                    name="Median (half take less)",
                    x=rows["program_name"],
                    y=rows["median_days"],
                    marker_color="#3366aa",
                ),
                go.Bar(
                    name="90th percentile (9 in 10 take less)",
                    x=rows["program_name"],
                    y=rows["p90_days"],
                    marker_color="#a9c1e6",
                ),
            ]
        )
        fig.update_layout(barmode="group", xaxis_title="Program", yaxis_title="Days")
        charts.append(figure(fig, f"{step}: days by program", 320))

    overall = df[df["step"] == "Lead to first payment"]
    weighted = (overall["median_days"] * overall["people"]).sum() / max(overall["people"].sum(), 1)
    tiles = html.Div(
        [
            kpi("People measured, lead to first payment", number(overall["people"].sum())),
            kpi(
                "Typical days, lead to first payment",
                f"{weighted:.0f}",
                "median, averaged across programs",
            ),
        ],
        className="kpis",
    )
    rows = [
        {
            "program": r.program_name,
            "step": r.step,
            "people": number(r.people),
            "median": f"{r.median_days:.0f}" if r.people else "n/a",
            "p90": f"{r.p90_days:.0f}" if r.people else "n/a",
        }
        for r in df.itertuples()
    ]
    note = html.P(
        "Each step uses everyone who has both dates, so the counts differ by step. Students "
        "without a lead record or a payment are not in the steps that need them. 20 "
        "applications whose applied date was impossible in the source are left out. The date "
        "range filters the application date.",
        className="note",
    )
    return html.Div(
        [
            tiles,
            *charts,
            table(
                "Days per step",
                rows,
                [
                    ("program", "Program"),
                    ("step", "Step"),
                    ("people", "People"),
                    ("median", "Median days"),
                    ("p90", "90th percentile days"),
                ],
            ),
            note,
        ]
    )
