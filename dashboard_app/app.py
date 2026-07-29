"""Streamlit-Oberflaeche fuer LiveWise NRW.

Diese Datei verbindet die einzelnen Bausteine:

- Daten laden
- Scores aus Rohwerten berechnen
- Nutzerpraeferenzen abfragen
- Karte, Ranking und Detailansicht anzeigen

Die fachliche Berechnung selbst steht in `scoring.py` und `neighborhood.py`.
"""

from __future__ import annotations

import re

import pandas as pd
import streamlit as st

from dashboard_app import config
from dashboard_app.data_loader import (
    load_communes,
    load_indicator_catalog,
    load_indicator_values,
    load_neighbor_distances,
    load_subscription_plans,
)
from dashboard_app.neighborhood import blend_own_and_neighbor_scores, compute_neighbor_dimension_scores
from dashboard_app.scoring import (
    complete_dimension_scores_for_ranking,
    compute_dimension_scores,
    compute_indicator_scores,
    compute_overall_scores,
)
from dashboard_app.visualizations import create_top10_map, dimension_bar_chart, radar_chart


ROLE_DEFAULTS = {
    "Standard": {},
    "Familie": {
        "Bildung": 10,
        "Gesundheit": 8,
        "Wohnen": 8,
        "Versorgung": 7,
        "Sicherheit": 7,
        "Mobilität": 6,
        "Umwelt": 5,
        "Arbeit": 4,
        "Digitalisierung": 3,
        "Demografie/Integration": 3,
    },
    "Studierende/Berufseinsteiger": {
        "Arbeit": 9,
        "Wohnen": 8,
        "Mobilität": 8,
        "Digitalisierung": 6,
        "Versorgung": 5,
        "Bildung": 5,
        "Gesundheit": 4,
        "Sicherheit": 4,
        "Umwelt": 3,
        "Demografie/Integration": 2,
    },
    "Senioren": {
        "Gesundheit": 10,
        "Versorgung": 8,
        "Sicherheit": 8,
        "Mobilität": 7,
        "Wohnen": 6,
        "Umwelt": 5,
        "Digitalisierung": 3,
        "Bildung": 2,
        "Arbeit": 1,
        "Demografie/Integration": 2,
    },
    "Preisbewusst": {
        "Wohnen": 10,
        "Arbeit": 7,
        "Versorgung": 7,
        "Mobilität": 6,
        "Digitalisierung": 4,
        "Sicherheit": 4,
        "Gesundheit": 4,
        "Bildung": 3,
        "Umwelt": 3,
        "Demografie/Integration": 2,
    },
    "Gesundheitsfokus": {
        "Gesundheit": 10,
        "Versorgung": 8,
        "Umwelt": 7,
        "Mobilität": 6,
        "Wohnen": 5,
        "Sicherheit": 5,
        "Digitalisierung": 3,
        "Bildung": 3,
        "Arbeit": 2,
        "Demografie/Integration": 2,
    },
    "Beratungsinstitution": {
        "Bildung": 7,
        "Gesundheit": 7,
        "Wohnen": 7,
        "Arbeit": 7,
        "Mobilität": 7,
        "Versorgung": 6,
        "Digitalisierung": 5,
        "Sicherheit": 5,
        "Umwelt": 5,
        "Demografie/Integration": 4,
    },
}


def _render_access_gate() -> None:
    """Einfacher Zugangs- und Abo-Dialog fuer den Prototyp."""

    if st.session_state.get("access_granted"):
        return

    st.title("LiveWise NRW")
    st.caption("Zugang")
    plans = load_subscription_plans()
    advisory_plans = plans[plans["target_user_type"].eq("advisory_institution")]

    with st.form("access_form"):
        account_name = st.text_input("Name oder Institution")
        usage_type = st.radio("Nutzung", ["Privatperson", "Beratungsinstitution"], horizontal=True)
        selected_role = st.selectbox("Rolle", list(ROLE_DEFAULTS))
        selected_plan = "Private Demo"
        subscription_active = True
        if usage_type == "Beratungsinstitution":
            options = advisory_plans["plan_name"].tolist() or ["Beratungsabo Basis"]
            selected_plan = st.selectbox("Abonnement", options)
            subscription_active = st.checkbox("Abonnement aktiv")
        submitted = st.form_submit_button("Anmelden")

    if submitted:
        if not account_name.strip():
            st.error("Bitte Name oder Institution angeben.")
        elif usage_type == "Beratungsinstitution" and not subscription_active:
            st.error("Beratungsinstitutionen benoetigen ein aktives Abonnement.")
        else:
            st.session_state["access_granted"] = True
            st.session_state["account_name"] = account_name.strip()
            st.session_state["usage_type"] = usage_type
            st.session_state["selected_role"] = selected_role
            st.session_state["subscription_plan"] = selected_plan
            st.rerun()

    st.stop()


DETAIL_CHART_CONFIG = {
    "displaylogo": False,
    "modeBarButtonsToRemove": [
        "zoom2d",
        "pan2d",
        "select2d",
        "lasso2d",
        "zoomIn2d",
        "zoomOut2d",
        "autoScale2d",
        "resetScale2d",
        "hoverClosestCartesian",
        "hoverCompareCartesian",
        "toggleSpikelines",
    ],
}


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


def _collect_preferences(dimensions: list[str], defaults: dict[str, int] | None = None) -> dict[str, int]:
    """Zeigt links die Praeferenz-Slider von 1 bis 10."""

    preferences = {}
    st.sidebar.header("Präferenzen")
    st.sidebar.caption("1 = wenig wichtig, 10 = sehr wichtig.")

    defaults = defaults or config.DEFAULT_PREFERENCES
    for dimension in dimensions:
        default = defaults.get(dimension, config.DEFAULT_PREFERENCES.get(dimension, 5))
        preferences[dimension] = st.sidebar.slider(
            dimension,
            min_value=1,
            max_value=10,
            value=int(default),
            step=1,
            help=config.DIMENSION_DESCRIPTIONS.get(dimension, "Keine Beschreibung hinterlegt."),
        )
    return preferences


def _rate_factor(unit: str | None) -> float | None:
    """Erkennt Bezugsraten wie 'je 10.000 Einwohner'."""

    match = re.search(r"je\s+([0-9][0-9. ]*)\s*Einwohner", str(unit or ""), flags=re.IGNORECASE)
    if not match:
        return None
    return float(match.group(1).replace(".", "").replace(" ", ""))


def _format_indicator_value(value: float | int | None, unit: str | None) -> str:
    """Formatiert Rohwerte lesbar, damit Raten nicht wie absolute Mengen wirken."""

    numeric = pd.to_numeric(value, errors="coerce")
    if pd.isna(numeric):
        return "nicht vorhanden"
    if _rate_factor(unit):
        return f"{float(numeric):.2f}".replace(".", ",")
    if abs(float(numeric)) >= 100:
        return f"{float(numeric):,.0f}".replace(",", ".")
    return f"{float(numeric):.2f}".replace(".", ",")


def _absolute_hint(indicator_name: str, value: float | int | None, unit: str | None, population: float | int | None) -> str:
    """Rechnet normierte Kennzahlen grob zurueck, wenn eine Einwohnerzahl vorliegt."""

    factor = _rate_factor(unit)
    numeric = pd.to_numeric(value, errors="coerce")
    pop = pd.to_numeric(population, errors="coerce")
    if not factor or pd.isna(numeric) or pd.isna(pop) or pop <= 0:
        return ""

    estimate = float(numeric) * float(pop) / factor
    name = str(indicator_name).lower()
    if any(term in name for term in ["supermarkt", "supermärkt", "schule", "kita", "hochschule", "krankenhaus", "arztpraxis", "bahnhof", "haltestelle"]):
        label = "Standorte"
    elif "platz" in name or "plätze" in name:
        label = "Plaetze"
    elif "haushalt" in name:
        label = "Haushalte"
    else:
        label = "absolute Basisgroesse"
    return f"entspricht ca. {estimate:,.0f} {label}".replace(",", ".")


def _city_absolute_values(
    indicator_scores: pd.DataFrame,
    city_id: str,
    population: float | int | None = None,
) -> pd.DataFrame:
    """Bereitet die Basiswerte fuer die Detailtabelle auf."""

    city_values = indicator_scores[indicator_scores["gemeindeschluessel"] == city_id].copy()
    city_values["score_indikator_roh"] = pd.to_numeric(city_values["score_indikator_roh"], errors="coerce").round(1)
    city_values["rohwert_numeric"] = pd.to_numeric(city_values["rohwert_numeric"], errors="coerce")

    result = city_values[
        [
            "dimension",
            "indikator_name",
            "rohwert_numeric",
            "einheit",
            "score_indikator_roh",
            "methodenklasse",
            "datenqualitaetsstatus",
        ]
    ].rename(
        columns={
            "dimension": "Bereich",
            "indikator_name": "Kennzahl",
            "rohwert_numeric": "Wert numerisch",
            "einheit": "Einheit",
            "score_indikator_roh": "Score aus Wert",
            "methodenklasse": "Datenbasis",
            "datenqualitaetsstatus": "Qualitaet",
        }
    )
    result["Wert"] = result.apply(
        lambda row: _format_indicator_value(row["Wert numerisch"], row["Einheit"]),
        axis=1,
    )
    result["Einordnung"] = result.apply(
        lambda row: _absolute_hint(row["Kennzahl"], row["Wert numerisch"], row["Einheit"], population),
        axis=1,
    )
    result = result[["Bereich", "Kennzahl", "Wert", "Einheit", "Einordnung", "Score aus Wert", "Datenbasis", "Qualitaet"]]
    return result.sort_values(["Bereich", "Kennzahl"])


def _city_dimension_facts(
    city_id: str,
    city_dimensions: pd.DataFrame,
    all_dimensions: pd.DataFrame,
    dimensions: list[str],
) -> pd.DataFrame:
    """Erstellt eine vollstaendige Dimensionsuebersicht fuer eine Kommune.

    Jede Kommune bekommt hier dieselben Dimensionen angezeigt. Wenn ein echter
    Stadt-/Kontextwert vorhanden ist, wird er genutzt. Wenn fuer eine Dimension
    kein Wert vorhanden ist, zeigen wir bewusst den NRW-Durchschnitt als
    neutralen Kontext und markieren ihn als solchen.
    """

    nrw_average = all_dimensions.groupby("dimension")["dimensionsscore"].mean().to_dict()
    existing = city_dimensions.set_index("dimension")
    rows = []
    for dimension in dimensions:
        if dimension in existing.index:
            row = existing.loc[dimension]
            rows.append(
                {
                    "Bereich": dimension,
                    "Fester Score": round(float(row["dimensionsscore"]), 1),
                    "Datenbasis": "Basis-/Kontextwert vorhanden",
                    "Anzahl Kennzahlen": int(row.get("anzahl_indikatoren", 0)),
                }
            )
        else:
            rows.append(
                {
                    "Bereich": dimension,
                    "Fester Score": round(float(nrw_average.get(dimension, 0)), 1),
                    "Datenbasis": "kein kommunaler Wert, NRW-Durchschnitt als Kontext",
                    "Anzahl Kennzahlen": 0,
                }
            )
    return pd.DataFrame(rows)


def _format_population(value: float | int | None) -> str:
    """Formatiert Einwohnerzahlen fuer die Kennzahlenleiste."""

    if pd.isna(value):
        return "nicht vorhanden"
    return f"{int(value):,}".replace(",", ".")


def _extract_selected_city_from_plotly(event) -> str | None:
    """Liest die angeklickte Kommune aus dem Plotly-Auswahlereignis.

    Streamlit gibt Plotly-Auswahlen als Objekt mit `selection.points` zurueck.
    Die Funktion ist absichtlich defensiv geschrieben, damit die App nicht
    abstuerzt, falls kein Punkt ausgewaehlt wurde.
    """

    try:
        points = event.selection.points
    except AttributeError:
        return None
    if not points:
        return None
    customdata = points[0].get("customdata")
    if isinstance(customdata, list):
        return str(customdata[0])
    if customdata:
        return str(customdata)
    return None


def main() -> None:
    st.set_page_config(page_title="LiveWise NRW", page_icon="LW", layout="wide")

    _render_access_gate()

    st.title("LiveWise NRW")
    st.caption("Dashboard-Prototyp: Wähle deine persönlichen Präferenzen und erlebe die personalisierte Entscheidungsunterstützung.")

    indicator_scores, own_dimension_scores = build_base_scores()
    dimensions = sorted(own_dimension_scores["dimension"].unique())
    communes = load_communes()

    with st.sidebar:
        st.header("Zugang")
        st.write(st.session_state.get("account_name", ""))
        st.write(st.session_state.get("usage_type", ""))
        if st.session_state.get("usage_type") == "Beratungsinstitution":
            st.write(st.session_state.get("subscription_plan", ""))
        if st.button("Abmelden"):
            for key in ["access_granted", "account_name", "usage_type", "selected_role", "subscription_plan"]:
                st.session_state.pop(key, None)
            st.rerun()
        st.divider()
    size_filter = st.sidebar.selectbox(
        "Kommunengröße",
        [
            "Alle Kommunen",
            "Großstädte (ab 100.000)",
            "Mittelstädte (20.000 bis 100.000)",
            "Kleinere Kommunen (bis 20.000)",
        ],
        help="Grenzt Ranking, Karte und Detailauswahl auf eine Größenklasse ein. So vergleichen sich Großstädte mit Großstädten statt mit Kleinstädten.",
    )
    role_defaults = ROLE_DEFAULTS.get(st.session_state.get("selected_role", "Standard"), {})
    preference_defaults = {**config.DEFAULT_PREFERENCES, **role_defaults}
    preferences = _collect_preferences(dimensions, preference_defaults)
    use_neighbors = st.sidebar.checkbox("Nachbarschaftseinfluss berücksichtigen", value=True)
    neighbor_influence = st.sidebar.slider(
        "Stärke des Nachbarschaftseinflusses",
        min_value=0,
        max_value=50,
        value=20,
        step=5,
        help="20 bedeutet: 80% eigener Dimensionsscore, 20% gewichteter Score der Nachbarkommunen.",
    )

    ranking_dimension_scores = own_dimension_scores
    if use_neighbors and neighbor_influence > 0:
        neighbor_scores = compute_neighbor_dimension_scores(own_dimension_scores, load_neighbor_distances())
        ranking_dimension_scores = blend_own_and_neighbor_scores(own_dimension_scores, neighbor_scores, neighbor_influence)

    # Fuer das Ranking werden fehlende Dimensionen neutral mit dem
    # NRW-Durchschnitt ergaenzt. So ist jede Kommune ueber dieselben
    # Dimensionen vergleichbar. Die Detailansicht bleibt davon unberuehrt.
    completed_ranking_dimensions = complete_dimension_scores_for_ranking(
        ranking_dimension_scores,
        communes,
        dimensions,
    )

    ranking = compute_overall_scores(completed_ranking_dimensions, preferences)
    ranking = ranking.merge(
        communes[["gemeindeschluessel", "repr_latitude", "repr_longitude", "einwohnerzahl"]],
        on="gemeindeschluessel",
        how="left",
    )

    # Groessenfilter: Kommunen treten nur gegen Kommunen aehnlicher Groesse an.
    # Die Scores bleiben unveraendert, nur die Vergleichsgruppe wird
    # eingegrenzt und die Rangnummern innerhalb der Gruppe neu vergeben.
    population = pd.to_numeric(ranking["einwohnerzahl"], errors="coerce")
    if size_filter == "Großstädte (ab 100.000)":
        ranking = ranking[population >= 100000].copy()
    elif size_filter == "Mittelstädte (20.000 bis 100.000)":
        ranking = ranking[(population >= 20000) & (population < 100000)].copy()
    elif size_filter == "Kleinere Kommunen (bis 20.000)":
        ranking = ranking[population < 20000].copy()
    if ranking.empty:
        st.warning("In dieser Größenklasse liegen keine Kommunen vor.")
        st.stop()
    ranking["ranking"] = ranking["gesamtscore"].rank(method="min", ascending=False, na_option="bottom").astype("Int64")

    top10 = ranking.head(10).copy()

    ranking_signature = (tuple(sorted(preferences.items())), use_neighbors, neighbor_influence, size_filter)
    if st.session_state.get("ranking_signature") != ranking_signature:
        st.session_state["selected_city"] = str(top10.iloc[0]["gemeindeschluessel"])
        st.session_state["ranking_signature"] = ranking_signature

    map_col, ranking_col = st.columns([2.2, 1])
    with map_col:
        st.subheader("Top-10-Karte NRW")
        st.caption("Die Karte zeigt dir deine aktuell 10 besten Kommunen. Durch Anklicken dieser erscheint unten eine Detailansicht.")
        map_event = st.plotly_chart(
            create_top10_map(top10),
            use_container_width=True,
            key="top10_map",
            on_select="rerun",
            selection_mode="points",
            config={"scrollZoom": False, "displayModeBar": False, "doubleClick": False},
        )
        selected_from_map = _extract_selected_city_from_plotly(map_event)
        if selected_from_map:
            st.session_state["selected_city"] = selected_from_map

    with ranking_col:
        st.subheader("Top 10 Kommunen")
        for _, row in top10.iterrows():
            button_label = f"{int(row['ranking'])}. {row['kommune']} - {row['gesamtscore']:.1f}"
            if st.button(button_label, key=f"select_{row['gemeindeschluessel']}", use_container_width=True):
                st.session_state["selected_city"] = str(row["gemeindeschluessel"])

    selected_city = st.session_state.get("selected_city", str(top10.iloc[0]["gemeindeschluessel"]))
    with st.expander("Andere Kommune suchen"):
        selected_city = st.selectbox(
            "Kommune",
            options=ranking["gemeindeschluessel"].tolist(),
            index=ranking["gemeindeschluessel"].tolist().index(selected_city)
            if selected_city in ranking["gemeindeschluessel"].tolist()
            else 0,
            format_func=lambda city_id: ranking.loc[ranking["gemeindeschluessel"] == city_id, "kommune"].iloc[0],
        )
        st.session_state["selected_city"] = selected_city

    selected_row = ranking[ranking["gemeindeschluessel"] == selected_city].iloc[0]
    city_dimensions = own_dimension_scores[own_dimension_scores["gemeindeschluessel"] == selected_city].copy()
    city_indicator_values = _city_absolute_values(indicator_scores, selected_city, selected_row.get("einwohnerzahl"))
    city_dimension_facts = _city_dimension_facts(selected_city, city_dimensions, own_dimension_scores, dimensions)

    st.header(str(selected_row["kommune"]))
    metrics = st.columns(4)
    metrics[0].metric("Ranking nach Praeferenzen", int(selected_row["ranking"]))
    metrics[1].metric("Personalisierter Score", f"{selected_row['gesamtscore']:.1f} / 100")
    metrics[2].metric("Einwohnerzahl", _format_population(selected_row["einwohnerzahl"]))
    metrics[3].metric("Basiskennzahlen", len(city_indicator_values))

    score_col, radar_col = st.columns([1.25, 1])
    with score_col:
        st.subheader("Basisscore der Kommune")
        st.caption("Diese Scores werden aus tatsächlichen Werten der Kommunen berechnet und entstehen durch den Vergleich dieser untereinander.")
        st.plotly_chart(
            dimension_bar_chart(
                city_dimension_facts.rename(columns={"Bereich": "dimension", "Fester Score": "dimensionsscore"})
            ),
            use_container_width=True,
            config=DETAIL_CHART_CONFIG,
        )

    with radar_col:
        st.subheader("Vergleich zum NRW-Durchschnitt")
        st.caption("Der NRW-Durchschnitt basiert auf den festen kommunalen Basis-Scores.")
        st.plotly_chart(
            radar_chart(
                city_dimension_facts.rename(columns={"Bereich": "dimension", "Fester Score": "dimensionsscore"}),
                own_dimension_scores,
            ),
            use_container_width=True,
            config=DETAIL_CHART_CONFIG,
        )

    st.subheader("Basisdaten der ausgewählten Kommune")
    st.caption("Diese Tabelle zeigt die konkreten Kennzahlen. Kreis-/NRW-Ersatzwerte sind als solche markiert und werden in der Scorelogik abgeschwaecht.")
    st.dataframe(city_indicator_values, use_container_width=True, hide_index=True)

    with st.expander("Berechnungslogik kurz erklärt"):
        st.markdown(
            """
            1. Jeder Indikator wird aus seinem Rohwert neu auf eine Skala von 1 bis 100 normiert.
            2. Wenn ein niedriger Rohwert besser ist, wird die Skala umgedreht.
            3. Der Score wird mit dem Datenqualitaetsfaktor multipliziert.
            4. Die Indikatoren einer Dimension werden je Kommune gemittelt.
            5. Fuer das Ranking werden fehlende Dimensionswerte neutral mit dem NRW-Durchschnitt ergaenzt.
            6. Optional wird fuer das Ranking ein gewichteter Nachbarschaftsscore beigemischt.
            7. Die Praeferenzen von 1 bis 10 gewichten die Dimensionen zum personalisierten Gesamtscore.
            8. Die Detailansicht zeigt feste Basiswerte und feste kommunale Scores, nicht die Praeferenzgewichtung.
            """
        )


if __name__ == "__main__":
    main()
