"""Visualisierungen fuer die Streamlit-App."""

from __future__ import annotations

import pandas as pd
import plotly.graph_objects as go
import pydeck as pdk


def create_map(ranking: pd.DataFrame) -> pdk.Deck | None:
    """Erzeugt eine einfache NRW-Punktkarte der Kommunen."""

    required = {"repr_latitude", "repr_longitude", "gesamtscore", "scorefarbe"}
    if not required.issubset(ranking.columns):
        return None

    map_data = ranking.dropna(subset=["repr_latitude", "repr_longitude", "gesamtscore"]).copy()
    if map_data.empty:
        return None

    map_data["tooltip"] = map_data.apply(
        lambda row: (
            f"<b>{row['kommune']}</b><br/>"
            f"Ranking: {row['ranking']}<br/>"
            f"Score: {row['gesamtscore']:.1f} / 100"
        ),
        axis=1,
    )

    layer = pdk.Layer(
        "ScatterplotLayer",
        data=map_data,
        get_position="[repr_longitude, repr_latitude]",
        get_fill_color="scorefarbe",
        get_radius=3200,
        pickable=True,
        opacity=0.9,
        stroked=True,
        get_line_color=[255, 255, 255],
        line_width_min_pixels=1,
    )

    return pdk.Deck(
        layers=[layer],
        initial_view_state=pdk.ViewState(latitude=51.48, longitude=7.55, zoom=6.35),
        map_style="light",
        tooltip={"html": "{tooltip}", "style": {"backgroundColor": "white", "color": "#111827"}},
    )


def dimension_bar_chart(city_dimensions: pd.DataFrame) -> go.Figure:
    """Balkendiagramm der Dimensionsscores einer Kommune."""

    plot_data = city_dimensions.sort_values("dimensionsscore", ascending=True)
    fig = go.Figure(
        go.Bar(
            x=plot_data["dimensionsscore"],
            y=plot_data["dimension"],
            orientation="h",
            text=plot_data["dimensionsscore"].round(1),
            textposition="outside",
            marker_color="#2563eb",
        )
    )
    fig.update_layout(
        height=max(320, len(plot_data) * 34),
        margin=dict(l=10, r=35, t=10, b=10),
        xaxis=dict(title="Score 0-100", range=[0, 105]),
        yaxis=dict(title=""),
        showlegend=False,
    )
    return fig


def radar_chart(city_dimensions: pd.DataFrame, all_dimensions: pd.DataFrame) -> go.Figure:
    """Vergleicht eine Kommune mit dem NRW-Durchschnitt."""

    nrw_average = all_dimensions.groupby("dimension", as_index=False)["dimensionsscore"].mean()
    merged = city_dimensions[["dimension", "dimensionsscore"]].merge(
        nrw_average,
        on="dimension",
        how="left",
        suffixes=("_stadt", "_nrw"),
    )

    labels = merged["dimension"].tolist()
    city_values = merged["dimensionsscore_stadt"].tolist()
    nrw_values = merged["dimensionsscore_nrw"].tolist()

    if labels:
        labels.append(labels[0])
        city_values.append(city_values[0])
        nrw_values.append(nrw_values[0])

    fig = go.Figure()
    fig.add_trace(go.Scatterpolar(r=city_values, theta=labels, fill="toself", name="Kommune"))
    fig.add_trace(go.Scatterpolar(r=nrw_values, theta=labels, fill="toself", name="NRW Durchschnitt"))
    fig.update_layout(
        height=380,
        margin=dict(l=20, r=20, t=25, b=20),
        polar=dict(radialaxis=dict(visible=True, range=[0, 100])),
        legend=dict(orientation="h", y=-0.12),
    )
    return fig
