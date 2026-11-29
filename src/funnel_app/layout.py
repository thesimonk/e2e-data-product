"""Page frame: header with refresh status, shared filters and one tab per view.

The layout is built per request, so each user only gets the tabs their role allows. The
filters sit above the tabs and every view reads them, so a choice carries across views.
"""

from __future__ import annotations

from datetime import datetime
from zoneinfo import ZoneInfo

from dash import Dash, Input, Output, dcc, html

from funnel_app.auth import current_user
from funnel_app.data import DataAccess, Filters
from funnel_app.views import funnel, marketing, revenue

NAIROBI = ZoneInfo("Africa/Nairobi")

TABS = [
    ("funnel", "Admissions funnel"),
    ("marketing", "Marketing efficiency"),
    ("revenue", "Revenue"),
    ("timing", "Time to convert"),
    ("quality", "Data quality"),
]

VIEWS = {"funnel": funnel, "marketing": marketing, "revenue": revenue}

FILTER_INPUTS = [
    Input("filter-intake", "value"),
    Input("filter-program", "value"),
    Input("filter-dates", "start_date"),
    Input("filter-dates", "end_date"),
]


def to_filters(intakes, programs, start, end) -> Filters:
    return Filters(
        intakes=tuple(intakes or ()),
        programs=tuple(programs or ()),
        date_from=datetime.fromisoformat(start).date() if start else None,
        date_to=datetime.fromisoformat(end).date() if end else None,
    )


def _format_time(value) -> str:
    if value is None:
        return "never"
    return value.astimezone(NAIROBI).strftime("%d %b %Y, %H:%M EAT")


def status_banner(data: DataAccess) -> html.Div:
    status = data.run_status()
    refreshed = f"Data last refreshed: {_format_time(status['last_refreshed'])}"
    latest = status["latest_status"]
    if latest == "failed":
        detail = (
            f"Latest run FAILED at {_format_time(status['latest_started_at'])}. "
            "The numbers below are from the last successful refresh."
        )
        return html.Div([refreshed, html.Br(), detail], className="banner banner-failed")
    label = {"success": "succeeded", "running": "is running now", None: "has not run yet"}[latest]
    return html.Div(f"{refreshed} | Latest pipeline run {label}", className="banner")


def build_layout(data: DataAccess) -> html.Div:
    user = current_user()
    tabs = [dcc.Tab(label=label, value=key) for key, label in TABS if user and user.can_view(key)]
    intakes = data.intakes()
    programs = data.programs()
    return html.Div(
        [
            html.Header(
                [
                    html.H1("Admissions and revenue dashboard"),
                    html.Div(
                        [
                            html.Span(f"{user.username} ({user.role})" if user else ""),
                            html.A("Sign out", href="/logout"),
                        ],
                        className="user",
                    ),
                ]
            ),
            html.Div(status_banner(data), id="status-banner"),
            dcc.Interval(id="status-refresh", interval=5 * 60 * 1000),
            html.Div(
                [
                    html.Label(
                        [
                            "Intake",
                            dcc.Dropdown(
                                id="filter-intake",
                                options=list(intakes["intake_code"]),
                                multi=True,
                                placeholder="All intakes",
                            ),
                        ]
                    ),
                    html.Label(
                        [
                            "Program",
                            dcc.Dropdown(
                                id="filter-program",
                                options=[
                                    {"label": n, "value": lin}
                                    for lin, n in zip(
                                        programs["program_lineage"],
                                        programs["program_name"],
                                        strict=True,
                                    )
                                ],
                                multi=True,
                                placeholder="All programs",
                            ),
                        ]
                    ),
                    html.Label(
                        [
                            "Date range",
                            dcc.DatePickerRange(
                                id="filter-dates",
                                display_format="D MMM YYYY",
                                clearable=True,
                                start_date_placeholder_text="From",
                                end_date_placeholder_text="To",
                            ),
                        ]
                    ),
                ],
                className="filters",
            ),
            dcc.Tabs(id="tabs", value=tabs[0].value if tabs else None, children=tabs),
            dcc.Loading(html.Div(id="view"), type="default"),
        ],
        className="page",
    )


def register_callbacks(app: Dash, data: DataAccess) -> None:
    @app.callback(Output("status-banner", "children"), Input("status-refresh", "n_intervals"))
    def refresh_status(_):
        return status_banner(data)

    @app.callback(Output("view", "children"), Input("tabs", "value"), *FILTER_INPUTS)
    def render_view(tab, intakes, programs, start, end):
        user = current_user()
        if user is None or tab is None or not user.can_view(tab):
            return html.P("You do not have access to this view.", className="empty")
        view = VIEWS.get(tab)
        if view is None:
            return html.P("This view is being built.", className="empty")
        return view.render(data, to_filters(intakes, programs, start, end))
