"""Vervollstaendigt die Dashboard-Release-Datenbasis.

Das Skript erzeugt ein vollstaendiges Kommune-mal-Indikator-Raster. Fehlende
Kommunalwerte werden nicht stillschweigend erfunden, sondern als Kreis- oder
NRW-Ersatzwerte markiert und mit reduziertem Qualitaetsfaktor versehen.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from dashboard_app.neighborhood import blend_own_and_neighbor_scores, compute_neighbor_dimension_scores
from dashboard_app.scoring import (
    complete_dimension_scores_for_ranking,
    compute_dimension_scores,
    compute_indicator_scores,
    compute_overall_scores,
)

DATA = ROOT / "data" / "processed" / "dashboard_release"

VALUE_COLUMNS = [
    "gemeindeschluessel",
    "kommune",
    "kreis_region",
    "dimension",
    "indikator_code",
    "indikator_name",
    "rohwert",
    "score_0_100",
    "score_qualitaetsgewichtet",
    "qualitaetsfaktor",
    "methodenklasse",
    "einheit",
    "quelle",
    "jahr",
    "raumebene_original",
    "raumebene_dashboard",
    "zuordnungsmethode",
    "vererbter_wert_bool",
    "methodischer_hinweis",
    "datenqualitaetsstatus",
    "score_status",
]

CONTEXT_COLUMNS = [
    "gemeindeschluessel",
    "kommune",
    "kreis_region",
    "dimension",
    "indikator_code",
    "indikator_name",
    "rohwert",
    "einheit",
    "quelle",
    "jahr",
    "raumebene_original",
    "raumebene_dashboard",
    "zuordnungsmethode",
    "vererbter_wert_bool",
    "methodischer_hinweis",
    "datenqualitaetsstatus",
    "score_status",
]

DIMENSION_SLUGS = {
    "Arbeit": "arbeit",
    "Bildung": "bildung",
    "Demografie/Integration": "demografie_integration",
    "Digitalisierung": "digitalisierung",
    "Gesundheit": "gesundheit",
    "Mobilität": "mobilitaet",
    "Sicherheit": "sicherheit",
    "Umwelt": "umwelt",
    "Versorgung": "versorgung",
    "Wohnen": "wohnen",
}


def read_csv(name: str) -> pd.DataFrame:
    return pd.read_csv(DATA / name, dtype={"gemeindeschluessel": str})


def mode_or_default(series: pd.Series, default: str) -> str:
    values = series.dropna().astype(str)
    if values.empty:
        return default
    return values.mode().iloc[0]


def complete_indicator_values() -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    values = read_csv("dashboard_indikatoren_long_v2.csv")
    catalog = read_csv("finale_indikatorliste_v2.csv")
    communes = read_csv("dashboard_kommunen_final_v2.csv")[
        ["gemeindeschluessel", "kommune", "kreis_region"]
    ].drop_duplicates()

    values["rohwert"] = pd.to_numeric(values["rohwert"], errors="coerce")
    existing = values.set_index(["gemeindeschluessel", "indikator_code"], drop=False)
    kreis_medians = values.groupby(["kreis_region", "indikator_code"])["rohwert"].median()
    nrw_medians = values.groupby("indikator_code")["rohwert"].median()
    year_lookup = values.groupby("indikator_code")["jahr"].agg(lambda s: mode_or_default(s, "Datenstand Quelle"))

    rows: list[dict] = []
    imputed_count = 0
    for _, commune in communes.iterrows():
        for _, indicator in catalog.iterrows():
            key = (commune["gemeindeschluessel"], indicator["indikator_code"])
            if key in existing.index:
                row = existing.loc[key].to_dict()
                rows.append(row)
                continue

            median_key = (commune["kreis_region"], indicator["indikator_code"])
            if median_key in kreis_medians.index and pd.notna(kreis_medians.loc[median_key]):
                value = float(kreis_medians.loc[median_key])
                quality = 0.45
                method = "Kreis_Ersatzwert"
                status = "ersatz_kreis_median"
                assignment = "Fehlender Kommunalwert durch Median vorhandener Werte im Kreis/Region ersetzt"
            else:
                value = float(nrw_medians.loc[indicator["indikator_code"]])
                quality = 0.25
                method = "NRW_Ersatzwert"
                status = "ersatz_nrw_median"
                assignment = "Fehlender Kommunalwert durch Median vorhandener NRW-Werte ersetzt"

            imputed_count += 1
            rows.append(
                {
                    "gemeindeschluessel": commune["gemeindeschluessel"],
                    "kommune": commune["kommune"],
                    "kreis_region": commune["kreis_region"],
                    "dimension": indicator["dimension"],
                    "indikator_code": indicator["indikator_code"],
                    "indikator_name": indicator["indikator_name"],
                    "rohwert": value,
                    "score_0_100": pd.NA,
                    "score_qualitaetsgewichtet": pd.NA,
                    "qualitaetsfaktor": quality,
                    "methodenklasse": method,
                    "einheit": indicator["einheit"],
                    "quelle": f"{indicator['quelle']} + dokumentierter Ersatzwert",
                    "jahr": year_lookup.get(indicator["indikator_code"], "Datenstand Quelle"),
                    "raumebene_original": "Kreis/NRW-Ersatzwert",
                    "raumebene_dashboard": "Kommune_Ersatzwert",
                    "zuordnungsmethode": assignment,
                    "vererbter_wert_bool": True,
                    "methodischer_hinweis": (
                        "Ersatzwert: Fuer diese Kommune lag kein belastbarer Einzelwert vor. "
                        "Der Wert wurde aus vorhandenen Kreis- bzw. NRW-Werten abgeleitet und "
                        "zaehlt in der Scorelogik nur mit reduziertem Qualitaetsfaktor."
                    ),
                    "datenqualitaetsstatus": status,
                    "score_status": "bedingt_nutzbar",
                }
            )

    completed = pd.DataFrame(rows)[VALUE_COLUMNS]
    completed["rohwert"] = pd.to_numeric(completed["rohwert"], errors="coerce")
    completed["qualitaetsfaktor"] = pd.to_numeric(completed["qualitaetsfaktor"], errors="coerce").fillna(1.0)
    population = read_csv("kommunen_basisdaten_2024")[["gemeindeschluessel", "einwohnerzahl_2024"]]
    population["einwohnerzahl_2024"] = pd.to_numeric(population["einwohnerzahl_2024"], errors="coerce")
    scoring_values = completed.merge(population, on="gemeindeschluessel", how="left")
    scoring_values["einwohnerzahl"] = scoring_values["einwohnerzahl_2024"]
    scoring_values["rohwert_numeric"] = scoring_values["rohwert"]
    scored = compute_indicator_scores(scoring_values, catalog)
    completed["score_0_100"] = scored["score_indikator_roh"].round(4)
    completed["score_qualitaetsgewichtet"] = scored["score_indikator_qualitaet"].round(4)
    completed = completed[VALUE_COLUMNS].sort_values(["gemeindeschluessel", "dimension", "indikator_code"])
    print(f"Completed indicator grid: {len(completed)} rows, imputed rows: {imputed_count}")
    return completed, catalog, communes


def quality_warning(group: pd.DataFrame) -> str:
    inherited = group["vererbter_wert_bool"].astype(str).str.lower().eq("true").sum()
    imputed = group["datenqualitaetsstatus"].astype(str).str.startswith("ersatz").sum()
    context = group["datenqualitaetsstatus"].astype(str).str.contains("kontext|historisch|stationswert", case=False, na=False).sum()
    parts = []
    if imputed:
        parts.append(f"{imputed} Werte sind dokumentierte Kreis-/NRW-Ersatzwerte")
    if inherited:
        parts.append(f"{inherited} Werte sind vererbt oder abgeleitet")
    if context:
        parts.append(f"{context} Werte sind Kontextwerte")
    return "; ".join(parts) if parts else "Kommunale Werte ohne besondere Datenluecke"


def update_wide_files(completed: pd.DataFrame, dimension_scores: pd.DataFrame) -> None:
    raw_pivot = completed.pivot(index="gemeindeschluessel", columns="indikator_code", values="rohwert")
    inherited_counts = (
        completed.assign(_flag=completed["vererbter_wert_bool"].astype(str).str.lower().eq("true"))
        .groupby(["gemeindeschluessel", "dimension"])["_flag"]
        .sum()
        .reset_index()
    )
    imputed_counts = (
        completed.assign(_flag=completed["datenqualitaetsstatus"].astype(str).str.startswith("ersatz"))
        .groupby("gemeindeschluessel")["_flag"]
        .sum()
    )
    quality_mean = completed.groupby("gemeindeschluessel")["qualitaetsfaktor"].mean()
    warnings = completed.groupby("gemeindeschluessel").apply(quality_warning, include_groups=False)

    for file_name in ["dashboard_kommunen_final_v2.csv", "dashboard_kommunen_final_mit_nachbarschaft.csv"]:
        wide = read_csv(file_name)
        wide = wide.set_index("gemeindeschluessel", drop=False)
        for indicator_code in raw_pivot.columns:
            col = f"ind_{indicator_code}"
            if col in wide.columns:
                wide[col] = raw_pivot[indicator_code]
        for dimension, slug in DIMENSION_SLUGS.items():
            subset = dimension_scores[dimension_scores["dimension"].eq(dimension)].set_index("gemeindeschluessel")
            score_col = f"score_{slug}"
            quality_col = f"score_{slug}_qualitaet"
            inherited_col = f"score_{slug}_vererbte_indikatoren"
            if score_col in wide.columns:
                wide[score_col] = subset["dimensionsscore"]
            if quality_col in wide.columns:
                wide[quality_col] = subset["durchschnitt_qualitaet"]
            if inherited_col in wide.columns:
                counts = inherited_counts[inherited_counts["dimension"].eq(dimension)].set_index("gemeindeschluessel")["_flag"]
                wide[inherited_col] = counts.reindex(wide.index).fillna(0).astype(int)
        for col in ["score_freizeit"]:
            if col in wide.columns:
                wide[col] = 50.0
        for col in ["score_freizeit_qualitaet"]:
            if col in wide.columns:
                wide[col] = 0.0
        for col in ["score_freizeit_vererbte_indikatoren"]:
            if col in wide.columns:
                wide[col] = 0
        if "durchschnittlicher_qualitaetsfaktor" in wide.columns:
            wide["durchschnittlicher_qualitaetsfaktor"] = quality_mean.reindex(wide.index).round(4)
        if "datenqualitaetsscore" in wide.columns:
            wide["datenqualitaetsscore"] = (quality_mean.reindex(wide.index) * 100).round(2)
        if "anzahl_verwendeter_indikatoren" in wide.columns:
            wide["anzahl_verwendeter_indikatoren"] = completed.groupby("gemeindeschluessel")["indikator_code"].nunique()
        if "anzahl_fehlender_score_indikatoren" in wide.columns:
            wide["anzahl_fehlender_score_indikatoren"] = 0
        for warning_col in ["warnhinweise_kommune", "hinweise_datenluecken"]:
            if warning_col in wide.columns:
                wide[warning_col] = warnings.reindex(wide.index)
        wide = wide.reset_index(drop=True)
        wide.to_csv(DATA / file_name, index=False)


def update_neighbor_file(dimension_scores: pd.DataFrame) -> pd.DataFrame:
    distances = pd.read_csv(
        DATA / "kommune_nachbarschaft_distanzen.csv",
        dtype={"gemeindeschluessel_basis": str, "gemeindeschluessel_nachbar": str},
    )
    neighbor_scores = compute_neighbor_dimension_scores(dimension_scores, distances)
    own = dimension_scores[["gemeindeschluessel", "kommune", "dimension", "dimensionsscore"]].rename(
        columns={"dimensionsscore": "eigener_score"}
    )
    out = own.merge(neighbor_scores, on=["gemeindeschluessel", "dimension"], how="left")
    out = out.rename(
        columns={
            "anzahl_nachbarn": "anzahl_nachbarn_mit_score",
        }
    )
    out["datenstatus"] = "eigener Wert und Nachbarschaft"
    out.loc[out["nachbarschaft_score"].isna(), "datenstatus"] = "nur eigener Wert"
    out["hinweis"] = "Nachbarschaft nach Distanz und Datenqualitaet gewichtet; Luftlinie, keine Fahrzeit."
    out = out[
        [
            "gemeindeschluessel",
            "kommune",
            "dimension",
            "eigener_score",
            "nachbarschaft_score",
            "anzahl_nachbarn_mit_score",
            "durchschnittliche_distanz_km",
            "datenstatus",
            "hinweis",
        ]
    ]
    out.to_csv(DATA / "nachbarschaft_scores_long.csv", index=False)
    return neighbor_scores


def profile_output(
    ranking: pd.DataFrame,
    completed_dimensions: pd.DataFrame,
    completed_values: pd.DataFrame,
    neighbor: bool = False,
    own_ranking: pd.DataFrame | None = None,
) -> pd.DataFrame:
    dimension_count = completed_dimensions["dimension"].nunique()
    used = completed_dimensions.dropna(subset=["dimensionsscore"]).groupby("gemeindeschluessel")["dimension"].apply(lambda s: ", ".join(sorted(s)))
    missing = completed_dimensions[completed_dimensions["dimensionsscore"].isna()].groupby("gemeindeschluessel")["dimension"].apply(lambda s: ", ".join(sorted(s)))
    context = completed_dimensions[completed_dimensions["durchschnitt_qualitaet"].lt(0.8)].groupby("gemeindeschluessel")["dimension"].apply(lambda s: ", ".join(sorted(s.unique())))
    q = completed_values.groupby("gemeindeschluessel")["qualitaetsfaktor"].mean()
    inherited = completed_values.assign(_flag=completed_values["vererbter_wert_bool"].astype(str).str.lower().eq("true")).groupby("gemeindeschluessel")["_flag"].mean()
    warn = completed_values.groupby("gemeindeschluessel").apply(quality_warning, include_groups=False)

    out = ranking.copy()
    if neighbor and own_ranking is not None:
        out = out.merge(
            own_ranking[["gemeindeschluessel", "gesamtscore"]].rename(columns={"gesamtscore": "passungsscore_ohne_nachbarschaft"}),
            on="gemeindeschluessel",
            how="left",
        )
        out = out.rename(
            columns={
                "gesamtscore": "passungsscore_mit_nachbarschaft",
                "ranking": "rankingposition_mit_nachbarschaft",
            }
        )
        out["score_delta_nachbarschaft"] = (
            out["passungsscore_mit_nachbarschaft"] - out["passungsscore_ohne_nachbarschaft"]
        ).round(4)
        out["verwendete_dimensionen"] = out["gemeindeschluessel"].map(used).fillna("")
        out["fehlende_dimensionen"] = out["gemeindeschluessel"].map(missing).fillna("")
        out["nachbarschaftsdimensionen"] = out["verwendete_dimensionen"]
        out["nachbarschaftseinfluss_status"] = "qualitaetsgewichtete Luftlinien-Nachbarschaft"
        out["nachbarschaft_warnung"] = "Prototypisch: keine Fahrzeit-/Routinglogik."
        return out[
            [
                "gemeindeschluessel",
                "kommune",
                "kreis_region",
                "passungsscore_ohne_nachbarschaft",
                "passungsscore_mit_nachbarschaft",
                "score_delta_nachbarschaft",
                "rankingposition_mit_nachbarschaft",
                "verwendete_dimensionen",
                "fehlende_dimensionen",
                "nachbarschaftsdimensionen",
                "nachbarschaftseinfluss_status",
                "nachbarschaft_warnung",
            ]
        ]

    out = out.rename(columns={"gesamtscore": "passungsscore_v2", "ranking": "rankingposition"})
    out["verwendete_dimensionen"] = out["gemeindeschluessel"].map(used).fillna("")
    out["fehlende_dimensionen"] = out["gemeindeschluessel"].map(missing).fillna("")
    out["kontextdimensionen"] = out["gemeindeschluessel"].map(context).fillna("")
    out["durchschnittlicher_qualitaetsfaktor"] = out["gemeindeschluessel"].map(q).round(4)
    out["anteil_vererbter_werte"] = out["gemeindeschluessel"].map(inherited).round(4)
    out["datenqualitaetswarnung"] = out["gemeindeschluessel"].map(warn).fillna("")
    out["score_status"] = out["durchschnittlicher_qualitaetsfaktor"].apply(
        lambda value: "belastbar" if value >= 0.8 else "bedingt_belastbar"
    )
    return out[
        [
            "gemeindeschluessel",
            "kommune",
            "kreis_region",
            "passungsscore_v2",
            "rankingposition",
            "verwendete_dimensionen",
            "fehlende_dimensionen",
            "kontextdimensionen",
            "durchschnittlicher_qualitaetsfaktor",
            "anteil_vererbter_werte",
            "datenqualitaetswarnung",
            "score_status",
        ]
    ]


def update_personalized_files(
    dimension_scores: pd.DataFrame,
    completed_values: pd.DataFrame,
    neighbor_scores: pd.DataFrame,
    communes: pd.DataFrame,
) -> None:
    profiles = json.loads((DATA / "user_profile_weights_v2.json").read_text())["profiles"]
    dimensions = sorted(dimension_scores["dimension"].unique())
    completed_dims = complete_dimension_scores_for_ranking(dimension_scores, communes, dimensions)
    blended_dims = blend_own_and_neighbor_scores(dimension_scores, neighbor_scores, 20)
    completed_blended = complete_dimension_scores_for_ranking(blended_dims, communes, dimensions)

    profile_to_file = {
        "standard": "personalized_scores_standard_v2.csv",
        "familie": "personalized_scores_familie_v2.csv",
        "berufseinsteiger": "personalized_scores_berufseinsteiger_v2.csv",
        "preisbewusst": "personalized_scores_preisbewusst_v2.csv",
        "gesundheitsfokus": "personalized_scores_gesundheitsfokus_v2.csv",
    }
    for profile_id, file_name in profile_to_file.items():
        weights = profiles[profile_id]["weights"]
        own = compute_overall_scores(completed_dims, weights)
        neighbor = compute_overall_scores(completed_blended, weights)
        profile_output(own, completed_dims, completed_values).to_csv(DATA / file_name, index=False)
        profile_output(neighbor, completed_blended, completed_values, neighbor=True, own_ranking=own).to_csv(
            DATA / file_name.replace("_v2.csv", "_mit_nachbarschaft.csv"),
            index=False,
        )


def update_metadata(completed: pd.DataFrame, catalog: pd.DataFrame) -> None:
    imputed = completed["datenqualitaetsstatus"].astype(str).str.startswith("ersatz").sum()
    meta = {
        "version": "v3_vollstaendige_werte_qualitaetsgewichtet",
        "municipalities": int(completed["gemeindeschluessel"].nunique()),
        "long_rows": int(len(completed)),
        "score_rows": int(completed["score_0_100"].notna().sum()),
        "indicator_count": int(completed["indikator_code"].nunique()),
        "expected_full_grid_rows": int(completed["gemeindeschluessel"].nunique() * catalog["indikator_code"].nunique()),
        "imputed_rows": int(imputed),
        "imputation_policy": {
            "kreis_median": "Wenn im selben Kreis/Region Werte vorhanden sind, wird der Median dieser vorhandenen Werte genutzt.",
            "nrw_median": "Wenn kein Kreiswert ableitbar ist, wird der Median aller vorhandenen NRW-Werte genutzt.",
            "quality_weighting": "Ersatzwerte bleiben sichtbar markiert und zaehlen nur mit Qualitaetsfaktor 0.45 bzw. 0.25.",
        },
        "warning_policy": [
            "Ersatzwerte sind keine gemessenen Kommunalwerte.",
            "Direkte Kommunalwerte sind Ersatzwerten vorzuziehen, sobald eine amtliche Quelle vorliegt.",
            "Nachbarschaftseinfluss ist Luftlinie, keine Fahrzeit- oder Routinglogik.",
        ],
        "dimension_coverage": completed.groupby("dimension")["gemeindeschluessel"].nunique().to_dict(),
        "methodenklasse_counts": completed["methodenklasse"].value_counts().to_dict(),
    }
    (DATA / "dashboard_metadata_v2.json").write_text(json.dumps(meta, indent=2, ensure_ascii=False))
    context_meta = {
        "rows": int(len(completed)),
        "municipalities": int(completed["gemeindeschluessel"].nunique()),
        "indicators": int(completed["indikator_code"].nunique()),
        "imputed_rows": int(imputed),
        "sources": completed.groupby("quelle").size().to_dict(),
        "quality_factors": completed.groupby("methodenklasse")["qualitaetsfaktor"].mean().round(4).to_dict(),
    }
    (DATA / "all_context_indicators_long.metadata.json").write_text(json.dumps(context_meta, indent=2, ensure_ascii=False))


def main() -> None:
    completed, catalog, communes = complete_indicator_values()
    completed.to_csv(DATA / "dashboard_indikatoren_long_v2.csv", index=False)
    completed[CONTEXT_COLUMNS].to_csv(DATA / "all_context_indicators_long.csv", index=False)

    population = read_csv("kommunen_basisdaten_2024")[["gemeindeschluessel", "einwohnerzahl_2024"]]
    population["einwohnerzahl_2024"] = pd.to_numeric(population["einwohnerzahl_2024"], errors="coerce")
    scored = completed.merge(population, on="gemeindeschluessel", how="left")
    scored["einwohnerzahl"] = scored["einwohnerzahl_2024"]
    scored["rohwert_numeric"] = scored["rohwert"]
    indicator_scores = compute_indicator_scores(scored, catalog)
    dimension_scores = compute_dimension_scores(indicator_scores)

    update_wide_files(completed, dimension_scores)
    neighbor_scores = update_neighbor_file(dimension_scores)
    update_personalized_files(dimension_scores, completed, neighbor_scores, communes)
    update_metadata(completed, catalog)
    print("Dashboard release completed and refreshed.")


if __name__ == "__main__":
    main()
