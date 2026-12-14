"""Explore a fixed USGS catalog snapshot. Start with python app.py."""
from pathlib import Path
import sqlite3

import pandas as pd
import plotly.graph_objects as go
from dash import Dash, Input, Output, dcc, html

ROOT = Path(__file__).resolve().parent
DB_PATH = ROOT / "data" / "earthquakes.db"
DAYS = pd.date_range("2026-11-10", "2026-12-09", freq="D")
BANDS = ("Shallow", "Intermediate", "Deep")
COLORS = {"Shallow": "#147B77", "Intermediate": "#C46B28", "Deep": "#5653A3"}
BAND_LABELS = {"Shallow": "<70 km", "Intermediate": "70–<300 km", "Deep": "≥300 km"}
INK = "#173A43"
LINE = "#dce5e6"


def read_events(minimum_magnitude, depth_bands, db_path=DB_PATH):
    """Query validated filters using bound parameters and a read-only connection."""
    selected = [band for band in BANDS if band in (depth_bands or [])]
    marks = ", ".join("?" for _ in selected)
    depth_filter = f"depth_band IN ({marks})" if selected else "0"
    query = f"""
        SELECT event_id, date_utc, time_utc, place, magnitude, depth_km, depth_band
        FROM earthquakes
        WHERE magnitude >= ? AND {depth_filter}
        ORDER BY time_utc, event_id
    """
    uri = Path(db_path).resolve().as_uri() + "?mode=ro"
    with sqlite3.connect(uri, uri=True) as conn:
        return pd.read_sql_query(query, conn, params=[minimum_magnitude, *selected])


def style_chart(fig, title, x_title, y_title):
    fig.update_layout(
        template="plotly_white", title=dict(text=title, x=0.02, xanchor="left",
                                            y=0.97, font=dict(size=19, color=INK)),
        font=dict(family="Arial, sans-serif", size=12, color=INK),
        paper_bgcolor="#ffffff", plot_bgcolor="#ffffff",
        margin=dict(l=65, r=26, t=70, b=65), height=320, autosize=True,
        legend=dict(orientation="h", x=0, y=1.015, yanchor="bottom", font=dict(size=11),
                    itemclick=False, itemdoubleclick=False),
        hoverlabel=dict(bgcolor="#ffffff", font_size=13),
    )
    fig.update_xaxes(title=x_title, gridcolor=LINE, zeroline=False, automargin=True)
    fig.update_yaxes(title=y_title, gridcolor=LINE, zeroline=False, automargin=True)
    return fig


def empty_chart(title, x_title, y_title):
    fig = style_chart(go.Figure(), title, x_title, y_title)
    fig.update_xaxes(visible=False)
    fig.update_yaxes(visible=False)
    fig.add_annotation(text="No matching events. Adjust the filters above.",
                       x=0.5, y=0.5, xref="paper", yref="paper", showarrow=False)
    return fig


def figures(events):
    """Build three different views of the same filtered events."""
    axes = [
        ("Earthquakes per day", "Date (UTC)", "Event count"),
        ("Events by focal depth", "Event count", "Depth band"),
        ("Magnitude and focal depth", "Depth below surface (km)", "Magnitude"),
    ]
    if events.empty:
        return [empty_chart(*spec) for spec in axes]

    # Include days without a matching event, preserving the full time window.
    counts = events.groupby("date_utc").size().reindex(DAYS.strftime("%Y-%m-%d"), fill_value=0)
    daily = go.Figure(go.Scatter(
        x=DAYS, y=counts.to_list(), mode="lines+markers", name="Daily count",
        showlegend=True, line=dict(color="#176A71", width=2.5), marker=dict(size=5),
        fill="tozeroy", fillcolor="rgba(20,123,119,0.10)",
        hovertemplate="%{x|%d %b %Y} UTC<br>%{y:,} events<extra></extra>",
    ))
    style_chart(daily, *axes[0])
    daily.update_xaxes(tickformat="%b %d", nticks=5, showgrid=False)
    daily.update_yaxes(rangemode="tozero")

    bars = go.Figure()
    scatter = go.Figure()
    for band in BANDS:
        group = events.loc[events["depth_band"] == band]
        count = len(group)
        # Show zero counts as well. Percentages are relative to the filtered total.
        bars.add_trace(go.Bar(
            x=[count], y=[band], orientation="h", name=band, showlegend=False,
            marker_color=COLORS[band], text=[f"{count:,}"], textposition="outside",
            cliponaxis=False, customdata=[[BAND_LABELS[band], count / len(events)]],
            hovertemplate="%{y} · %{customdata[0]}<br>%{x:,} events · %{customdata[1]:.1%} of selection<extra></extra>",
        ))
        if count:
            scatter.add_trace(go.Scatter(
                x=group["depth_km"].to_list(), y=group["magnitude"].to_list(),
                mode="markers", name=band,
                marker=dict(size=7, color=COLORS[band], opacity=0.64),
                customdata=group[["place", "time_utc", "event_id"]].to_numpy(),
                hovertemplate="<b>%{customdata[0]}</b><br>%{customdata[1]} UTC"
                              "<br>Depth %{x:.1f} km · M %{y:.1f}<br>ID %{customdata[2]}<extra>%{fullData.name}</extra>",
            ))
    style_chart(bars, *axes[1])
    bars.update_layout(barmode="overlay", bargap=0.48)
    bars.update_yaxes(categoryorder="array", categoryarray=list(reversed(BANDS)), showgrid=False)
    bars.update_xaxes(range=[0, max(1, events["depth_band"].value_counts().max() * 1.18)])
    style_chart(scatter, *axes[2])
    scatter.update_layout(legend_title_text="Depth band")
    return [daily, bars, scatter]


def dashboard_view(minimum_magnitude, depth_bands, db_path=DB_PATH):
    events = read_events(minimum_magnitude, depth_bands, db_path)
    if events.empty:
        stats = ("0", "—", "—")
    else:
        stats = (f"{len(events):,}", f"{events.magnitude.max():.1f}",
                 f"{events.depth_km.median():.1f} km")
    return (*stats, *figures(events))


def metric(label, value_id):
    return html.Div([html.Span(label), html.Strong(id=value_id)], className="metric")


def chart(element_id, wide=False):
    return html.Div(dcc.Graph(id=element_id, responsive=True,
                              config={"displayModeBar": "hover", "displaylogo": False,
                                      "modeBarButtonsToRemove": ["select2d", "lasso2d"]}),
                    className="chart wide" if wide else "chart")


app = Dash(__name__, assets_folder=str(ROOT / "assets"),
           title="Earthquake Catalog | USGS data", update_title=None)
app.layout = html.Main([
    html.Header([
        html.Div([html.Span("USGS", className="source-mark"),
                  html.Span("EARTHQUAKE CATALOG")], className="masthead"),
        html.H1("A month of global earthquakes"),
        html.P("Explore when earthquakes occurred, how deep they were, and how magnitude varied across depths."),
        html.Div("10 Nov – 09 Dec 2026   /   UTC   /   Recorded magnitude ≥4.0", className="dateline"),
    ]),
    html.Section([
        html.Div([html.Label("Minimum magnitude", htmlFor="magnitude"),
                  dcc.Slider(id="magnitude", min=4, max=9, step=0.1, value=4,
                             marks={i: str(i) for i in range(4, 10)},
                             tooltip={"placement": "bottom", "always_visible": False})],
                 className="slider-control"),
        html.Fieldset([html.Legend("Focal depth"), dcc.Checklist(
            id="depth-bands", options=[{"label": f"{b} ({BAND_LABELS[b]})", "value": b} for b in BANDS],
            value=list(BANDS), inputClassName="depth-check", labelClassName="depth-choice")]),
    ], className="filters", **{"aria-label": "Catalog filters"}),
    html.Section([metric("Matching events", "matches"), metric("Largest magnitude", "max-mag"),
                  metric("Median focal depth", "median-depth")], className="metrics",
                 **{"aria-label": "Filtered summary", "aria-live": "polite"}),
    html.Section([chart("daily"), chart("bands"), chart("scatter", wide=True)],
                 className="chart-grid", **{"aria-label": "Interactive charts"}),
    html.Footer([html.Span("Source: USGS Earthquake Catalog · Global event records, UTC."),
                 html.A("Catalog documentation ↗", href="https://earthquake.usgs.gov/fdsnws/event/1/",
                        target="_blank", rel="noopener noreferrer")]),
])


@app.callback(
    Output("matches", "children"), Output("max-mag", "children"), Output("median-depth", "children"),
    Output("daily", "figure"), Output("bands", "figure"), Output("scatter", "figure"),
    Input("magnitude", "value"), Input("depth-bands", "value"),
)
def update_dashboard(minimum_magnitude, depth_bands):
    """Re-query SQLite whenever a control changes; update all six outputs together."""
    return dashboard_view(minimum_magnitude, depth_bands)


if __name__ == "__main__":
    app.run(debug=False)
