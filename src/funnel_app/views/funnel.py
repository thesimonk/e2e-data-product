"""Admissions funnel: leads -> applications -> admitted -> paid, by intake, program and channel.

Definitions match sql/queries/q1_funnel_by_intake_program.sql and docs/user_guide.md.
"""

from __future__ import annotations

import plotly.graph_objects as go
from dash import dash_table, html

from funnel_app.charts import COLOURS, empty, figure, kpi, number, pct
from funnel_app.data import DataAccess, Filters

STEPS = [
    ("leads", "Leads"),
    ("applications", "Applications"),
    ("admitted", "Admitted"),
    ("paid", "Paying students"),
]


def render(data: DataAccess, filters: Filters) -> html.Div:
    df = data.funnel(filters)
    total = df[df["level"] == "total"]
    if total.empty or total[["leads", "applications"]].sum().sum() == 0:
        return empty()
    t = total.iloc[0]
    names = dict(
        zip(data.programs()["program_lineage"], data.programs()["program_name"], strict=True)
    )

    tiles = html.Div(
        [kpi(label, number(t[key])) for key, label in STEPS]
        + [kpi("Lead to paying student", pct(t["paid"], t["leads"]))],
        className="kpis",
    )

    funnel_fig = go.Figure(
        go.Funnel(
            y=[label for _, label in STEPS],
            x=[t[key] for key, _ in STEPS],
            textinfo="value+percent previous",
            marker={"color": [COLOURS[key] for key, _ in STEPS]},
        )
    )
    funnel_chart = figure(
        funnel_fig, "Admissions funnel (people), with conversion from the step before", 340
    )

    by_channel = df[df["level"] == "channel"].copy()
    by_channel["lead_to_paid_pct"] = (100 * by_channel["paid"] / by_channel["leads"]).where(
        by_channel["leads"] > 0
    )
    by_channel = by_channel.sort_values("paid", ascending=True)
    channel_fig = go.Figure(
        [
            go.Bar(
                name=label,
                y=by_channel["channel_name"],
                x=by_channel[key],
                orientation="h",
                marker_color=COLOURS[key],
            )
            for key, label in STEPS
        ]
    )
    channel_fig.update_layout(barmode="group", xaxis_title="People", yaxis_title="Channel")
    channel_chart = figure(channel_fig, "Funnel by channel the student came through", 460)

    rows = df[df["level"] == "intake_program"].copy()
    rows["program"] = rows["program_lineage"].map(names)
    rows["lead_to_application"] = [
        pct(a, b) for a, b in zip(rows["applications"], rows["leads"], strict=True)
    ]
    rows["application_to_admitted"] = [
        pct(a, b) for a, b in zip(rows["admitted"], rows["applications"], strict=True)
    ]
    rows["admitted_to_paid"] = [
        pct(a, b) for a, b in zip(rows["paid"], rows["admitted"], strict=True)
    ]
    rows = rows.sort_values(["intake_code", "program"])
    columns = [
        ("intake_code", "Intake"),
        ("program", "Program"),
        ("leads", "Leads"),
        ("applications", "Applications"),
        ("admitted", "Admitted"),
        ("paid", "Paying"),
        ("lead_to_application", "Lead to application"),
        ("application_to_admitted", "Application to admitted"),
        ("admitted_to_paid", "Admitted to paying"),
    ]
    table = html.Div(
        [
            html.H3("By intake and program", style={"fontSize": "1rem", "margin": "8px 4px"}),
            dash_table.DataTable(
                data=rows[[c for c, _ in columns]].to_dict("records"),
                columns=[{"id": c, "name": n} for c, n in columns],
                sort_action="native",
                page_size=15,
                style_cell={"fontFamily": "inherit", "fontSize": 13, "padding": "6px"},
                style_header={"fontWeight": "600"},
            ),
        ],
        className="card",
    )
    note = html.P(
        "Leads are people with a lead for the intake (first intake starting at least 14 days "
        "after the lead was created). Paying students have paid more than they were refunded. "
        "The date range filters when the lead or application happened.",
        className="note",
    )
    return html.Div([tiles, funnel_chart, channel_chart, table, note])
