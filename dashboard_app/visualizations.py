"""Visualisierungen fuer die Streamlit-App."""

from __future__ import annotations

import pandas as pd
import plotly.graph_objects as go


def create_top10_map(top10: pd.DataFrame) -> go.Figure:
    """Erzeugt eine ruhige NRW-Karte mit nur den Top-10-Kommunen.

    Die Karte ist bewusst auf NRW zentriert und zeigt nicht alle 396 Kommunen,
    sondern nur die aktuell besten 10 Treffer. Dadurch bleibt die Ansicht
    uebersichtlich und die Auswahl einer Stadt ist einfacher.
    """

    map_data = top10.dropna(subset=["repr_latitude", "repr_longitude", "gesamtscore"]).copy()
    map_data["rang_text"] = map_data["ranking"].astype(int).astype(str)
    map_data["hover_text"] = map_data.apply(
        lambda row: f"{row['ranking']}. {row['kommune']}<br>Score: {row['gesamtscore']:.1f} / 100",
        axis=1,
    )

    fig = go.Figure(
        go.Scattermapbox(
            lat=map_data["repr_latitude"],
            lon=map_data["repr_longitude"],
            mode="markers+text",
            text=map_data["rang_text"],
            textposition="middle center",
            textfont=dict(color="white", size=12),
            customdata=map_data["gemeindeschluessel"],
            hovertext=map_data["hover_text"],
            hoverinfo="text",
            marker=dict(size=28, color="#2563eb", opacity=0.9),
            selected=dict(marker=dict(size=34, color="#16a34a")),
            unselected=dict(marker=dict(opacity=0.75)),
        )
    )
    fig.update_layout(
        height=560,
        margin=dict(l=0, r=0, t=0, b=0),
        clickmode="event+select",
        dragmode=False,
        mapbox=dict(
            style="open-street-map",
            center=dict(lat=51.48, lon=7.55),
            zoom=6.25,
        ),
    )
    return fig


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
        xaxis=dict(title="Score 1-100", range=[0, 105]),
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
