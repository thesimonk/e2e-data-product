"""Marketing efficiency: cost per lead and cost per enrolled student by paid channel.

Definitions match sql/queries/q2_cost_per_lead_and_enrolled.sql and docs/user_guide.md.
"""

from __future__ import annotations

import pandas as pd
import plotly.graph_objects as go
from dash import html

from funnel_app.charts import empty, figure, kes, kpi, number, table
from funnel_app.data import DataAccess, Filters


def _trend(df, column: str, title: str, axis: str) -> html.Div:
    fig = go.Figure(
        [
            go.Scatter(
                name=channel,
                x=rows["month_start"],
                y=rows[column],
                mode="lines+markers",
                hovertemplate="%{x|%b %Y}: KES %{y:,.0f}<extra>" + channel + "</extra>",
            )
            for channel, rows in df.groupby("channel_name")
        ]
    )
    fig.update_layout(xaxis_title="Month", yaxis_title=axis, yaxis_tickformat=",.0f")
    return figure(fig, title)


def render(data: DataAccess, filters: Filters) -> html.Div:
    df = data.marketing(filters)
    if df.empty or df["spend_kes"].sum() == 0:
        return empty()

    spend, leads, enrolled = df["spend_kes"].sum(), df["leads"].sum(), df["enrolled"].sum()
    tiles = html.Div(
        [
            kpi("Spend on paid channels", kes(spend)),
            kpi("Leads from paid channels", number(leads)),
            kpi("Students enrolled from paid channels", number(enrolled)),
            kpi("Cost per lead", kes(spend / leads) if leads else "n/a"),
            kpi("Cost per enrolled student", kes(spend / enrolled) if enrolled else "n/a"),
        ],
        className="kpis",
    )

    period = df.groupby("channel_name")[["spend_kes", "leads", "enrolled"]].sum().reset_index()
    period["cost_per_enrolled"] = period["spend_kes"] / period["enrolled"].where(
        period["enrolled"] > 0
    )
    period["cost_per_lead"] = period["spend_kes"] / period["leads"].where(period["leads"] > 0)
    period = period.sort_values("cost_per_enrolled")
    bars = go.Figure(
        go.Bar(
            x=period["cost_per_enrolled"],
            y=period["channel_name"],
            orientation="h",
            marker_color="#3366aa",
            text=[kes(v) if pd.notna(v) else "no students" for v in period["cost_per_enrolled"]],
            textposition="outside",
            hovertemplate="%{y}: KES %{x:,.0f} per enrolled student<extra></extra>",
        )
    )
    bars.update_layout(
        xaxis_title="KES per enrolled student", yaxis_title="Channel", xaxis_tickformat=",.0f"
    )

    period_rows = [
        {
            "channel": r.channel_name,
            "spend": f"{r.spend_kes:,.0f}",
            "leads": number(r.leads),
            "enrolled": number(r.enrolled),
            "cpl": f"{r.cost_per_lead:,.0f}" if pd.notna(r.cost_per_lead) else "n/a",
            "cpe": f"{r.cost_per_enrolled:,.0f}" if pd.notna(r.cost_per_enrolled) else "n/a",
        }
        for r in period.itertuples()
    ]
    notes = [
        "Only paid channels have spend. Referral, organic, WhatsApp and events cost is not "
        "recorded, so they are not shown here; see the funnel view for their students.",
        "A student counts as enrolled in the month of their first payment, credited to the "
        "channel of their lead. Rolling figures use the month shown and the two before it.",
        "15 campaign-months have no spend row in the marketing sheet; those months show less "
        "spend than was really spent (see the Data quality view).",
        "The intake filter does not apply here: spend is recorded by month, not by intake.",
    ]
    if filters.programs:
        notes.append("Filtered by program: brand-awareness spend has no program and is left out.")
    return html.Div(
        [
            tiles,
            _trend(
                df,
                "rolling_3m_cost_per_lead_kes",
                "Cost per lead by channel (3-month rolling)",
                "KES per lead",
            ),
            _trend(
                df,
                "rolling_3m_cost_per_enrolled_kes",
                "Cost per enrolled student by channel (3-month rolling)",
                "KES per enrolled student",
            ),
            figure(bars, "Cost per enrolled student over the selected period", 340),
            table(
                "Selected period by channel (KES)",
                period_rows,
                [
                    ("channel", "Channel"),
                    ("spend", "Spend"),
                    ("leads", "Leads"),
                    ("enrolled", "Enrolled"),
                    ("cpl", "Cost per lead"),
                    ("cpe", "Cost per enrolled"),
                ],
            ),
            *[html.P(n, className="note") for n in notes],
        ]
    )
