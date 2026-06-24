"""Streamlit-Oberflaeche fuer LiveWise NRW.

Diese Datei verbindet die einzelnen Bausteine:

- Daten laden
- Scores aus Rohwerten berechnen
- Nutzerpraeferenzen abfragen
- Karte, Ranking und Detailansicht anzeigen

Die fachliche Berechnung selbst steht in `scoring.py` und `neighborhood.py`.
"""

from __future__ import annotations

import pandas as pd
import streamlit as st

from dashboard_app import config
from dashboard_app.data_loader import (
    load_communes,
    load_indicator_catalog,
    load_indicator_values,
    load_neighbor_distances,
)
from dashboard_app.neighborhood import blend_own_and_neighbor_scores, compute_neighbor_dimension_scores
from dashboard_app.scoring import compute_dimension_scores, compute_indicator_scores, compute_overall_scores
from dashboard_app.visualizations import create_map, dimension_bar_chart, radar_chart


@st.cache_data(show_spinner=False)
def build_base_scores() -> tuple[pd.DataFrame, pd.DataFrame]:
    """Berechnet Indikator- und Dimensionsscores aus Rohwerten.

    Streamlit cached das Ergebnis, damit die App schnell reagiert. Inhaltlich
    bleibt die Berechnung trotzdem dynamisch: Wenn die CSV-Dateien geaendert
    werden und die App neu gestartet wird, werden die Scores neu berechnet.
    """

    values = load_indicator_values()
    catalog = load_indicator_catalog()
    indicator_scores = compute_indicator_scores(values, catalog)
    dimension_scores = compute_dimension_scores(indicator_scores)
    return indicator_scores, dimension_scores


def _collect_preferences(dimensions: list[str]) -> dict[str, int]:
    """Zeigt links die Praeferenz-Slider von 1 bis 10."""

    preferences = {}
    st.sidebar.header("Praeferenzen")
    st.sidebar.caption("1 = wenig wichtig, 10 = sehr wichtig. Das sind keine Stadt-Scores.")

    for dimension in dimensions:
        default = config.DEFAULT_PREFERENCES.get(dimension, 5)
        note = config.DIMENSION_NOTES.get(dimension, "Hinweis fehlt")
        preferences[dimension] = st.sidebar.slider(
            f"{dimension} ({note})",
            min_value=1,
            max_value=10,
            value=int(default),
            step=1,
        )
    return preferences


def _city_absolute_values(indicator_scores: pd.DataFrame, city_id: str) -> pd.DataFrame:
    """Bereitet die absoluten Basiswerte fuer die Detailtabelle auf."""

    city_values = indicator_scores[indicator_scores["gemeindeschluessel"] == city_id].copy()
    columns = [
        "dimension",
        "indikator_name",
        "rohwert",
        "einheit",
        "quelle",
        "jahr",
        "berechnungslogik",
        "methodischer_hinweis",
        "datenqualitaetsstatus",
    ]
    available = [column for column in columns if column in city_values.columns]
    return city_values[available].sort_values(["dimension", "indikator_name"])


def main() -> None:
    st.set_page_config(page_title="LiveWise NRW", page_icon="LW", layout="wide")

    st.title("LiveWise NRW")
    st.caption("Ein einfacher Dashboard-Prototyp: Rohdaten werden live zu Scores, Rankings und Stadtvergleichen berechnet.")

    indicator_scores, own_dimension_scores = build_base_scores()
    dimensions = sorted(own_dimension_scores["dimension"].unique())

    preferences = _collect_preferences(dimensions)
    use_neighbors = st.sidebar.checkbox("Nachbarschaftseinfluss beruecksichtigen", value=True)
    neighbor_influence = st.sidebar.slider(
        "Staerke des Nachbarschaftseinflusses",
        min_value=0,
        max_value=50,
        value=20,
        step=5,
        help="20 bedeutet: 80% eigener Dimensionsscore, 20% gewichteter Score der Nachbarkommunen.",
    )

    dimension_scores = own_dimension_scores
    if use_neighbors and neighbor_influence > 0:
        neighbor_scores = compute_neighbor_dimension_scores(own_dimension_scores, load_neighbor_distances())
        dimension_scores = blend_own_and_neighbor_scores(own_dimension_scores, neighbor_scores, neighbor_influence)

    ranking = compute_overall_scores(dimension_scores, preferences)
    communes = load_communes()
    ranking = ranking.merge(
        communes[["gemeindeschluessel", "repr_latitude", "repr_longitude", "einwohnerzahl"]],
        on="gemeindeschluessel",
        how="left",
    )

    map_col, ranking_col = st.columns([2.2, 1])
    with map_col:
        st.subheader("NRW-Rankingkarte")
        deck = create_map(ranking)
        if deck:
            st.pydeck_chart(deck, use_container_width=True)
        else:
            st.info("Karte kann nicht angezeigt werden, weil Koordinaten fehlen.")

    with ranking_col:
        st.subheader("Top 10 Kommunen")
        for _, row in ranking.head(10).iterrows():
            st.metric(
                label=f"{int(row['ranking'])}. {row['kommune']}",
                value=f"{row['gesamtscore']:.1f}",
                help=f"Scoreklasse: {row['scoreklasse']}",
            )

    selected_city = st.selectbox(
        "Kommune fuer Details auswaehlen",
        options=ranking["gemeindeschluessel"].tolist(),
        format_func=lambda city_id: ranking.loc[ranking["gemeindeschluessel"] == city_id, "kommune"].iloc[0],
    )
    selected_row = ranking[ranking["gemeindeschluessel"] == selected_city].iloc[0]
    city_dimensions = dimension_scores[dimension_scores["gemeindeschluessel"] == selected_city].copy()

    st.header(str(selected_row["kommune"]))
    metrics = st.columns(4)
    metrics[0].metric("Ranking", int(selected_row["ranking"]))
    metrics[1].metric("Gesamtscore", f"{selected_row['gesamtscore']:.1f} / 100")
    metrics[2].metric("Genutzte Dimensionen", int(selected_row["anzahl_genutzte_dimensionen"]))
    metrics[3].metric("Einwohnerzahl", f"{int(selected_row['einwohnerzahl']):,}".replace(",", ".") if pd.notna(selected_row["einwohnerzahl"]) else "n/a")

    score_col, radar_col = st.columns([1.25, 1])
    with score_col:
        st.subheader("Separate Scores der Kommune")
        st.plotly_chart(dimension_bar_chart(city_dimensions), use_container_width=True)

    with radar_col:
        st.subheader("Vergleich zum NRW-Durchschnitt")
        st.plotly_chart(radar_chart(city_dimensions, dimension_scores), use_container_width=True)

    st.subheader("Absolute Basisdaten der ausgewaehlten Kommune")
    st.caption("Diese Tabelle zeigt die Rohwerte, aus denen die Scores berechnet werden.")
    st.dataframe(_city_absolute_values(indicator_scores, selected_city), use_container_width=True, hide_index=True)

    with st.expander("Berechnungslogik kurz erklaert"):
        st.markdown(
            """
            1. Jeder Indikator wird aus seinem Rohwert neu auf eine Skala von 0 bis 100 normiert.
            2. Wenn ein niedriger Rohwert besser ist, wird die Skala umgedreht.
            3. Der Score wird mit dem Datenqualitaetsfaktor multipliziert.
            4. Die Indikatoren einer Dimension werden je Kommune gemittelt.
            5. Optional wird ein gewichteter Nachbarschaftsscore beigemischt.
            6. Die Praeferenzen von 1 bis 10 gewichten die Dimensionen zum Gesamtscore.
            """
        )


if __name__ == "__main__":
    main()
