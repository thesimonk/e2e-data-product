"""Shared chart and component helpers so every view follows the same standards: a title that
says what is shown, labelled axes with units, thousands separators, and a clear empty state."""

from __future__ import annotations

import plotly.graph_objects as go
from dash import dcc, html

COLOURS = {
    "leads": "#90a4ae",
    "applications": "#5c8ac6",
    "admitted": "#3366aa",
    "paid": "#1b7f3b",
    "collected": "#1b7f3b",
    "outstanding": "#d98c1f",
    "kept": "#8e9aa6",
}
EMPTY_MESSAGE = "No data for these filters. Try a wider date range or clear a filter."


def figure(fig: go.Figure, title: str, height: int = 380) -> dcc.Graph:
    fig.update_layout(
        title={"text": title, "x": 0, "xanchor": "left", "font": {"size": 16}},
        template="simple_white",
        height=height,
        margin={"l": 60, "r": 20, "t": 60, "b": 50},
        legend={"orientation": "h", "y": -0.2},
        separators=".,",
        hoverlabel={"namelength": -1},
    )
    return html.Div(dcc.Graph(figure=fig, config={"displaylogo": False}), className="card")


def empty(message: str = EMPTY_MESSAGE) -> html.P:
    return html.P(message, className="empty")


def kpi(label: str, value: str, note: str | None = None) -> html.Div:
    parts = [html.Div(value, className="value"), html.Div(label, className="label")]
    if note:
        parts.append(html.Div(note, className="label"))
    return html.Div(parts, className="kpi")


def number(value: float) -> str:
    return f"{value:,.0f}"


def kes(value: float) -> str:
    """Short money label for tiles: KES 1.2M, KES 450K."""
    for size, suffix in ((1e9, "B"), (1e6, "M"), (1e3, "K")):
        if abs(value) >= size:
            return f"KES {value / size:,.1f}{suffix}"
    return f"KES {value:,.0f}"


def pct(part: float, whole: float) -> str:
    return f"{100 * part / whole:.1f}%" if whole else "n/a"


def table(title: str, rows: list[dict], columns: list[tuple[str, str]]) -> html.Div:
    """A plain, readable table: one header row, then the rows in the order given."""
    header = html.Tr([html.Th(name) for _, name in columns])
    body = [html.Tr([html.Td(row[key]) for key, _ in columns]) for row in rows]
    return html.Div(
        [
            html.H3(title, className="table-title"),
            html.Div(html.Table([html.Thead(header), html.Tbody(body)]), className="table-wrap"),
        ],
        className="card",
    )
