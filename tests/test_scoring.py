import unittest

import pandas as pd

from dashboard_app.scoring import (
    _normalize_indicator,
    complete_dimension_scores_for_ranking,
    compute_dimension_scores,
    compute_indicator_scores,
    compute_overall_scores,
    score_class,
)


class ScoringTests(unittest.TestCase):
    def test_indicator_direction_and_scale(self) -> None:
        values = pd.DataFrame(
            {
                "gemeindeschluessel": ["1", "2", "3", "1", "2", "3"],
                "kommune": ["A", "B", "C", "A", "B", "C"],
                "kreis_region": ["R"] * 6,
                "dimension": ["Angebot"] * 3 + ["Belastung"] * 3,
                "indikator_code": ["angebot"] * 3 + ["belastung"] * 3,
                "rohwert_numeric": [10.0, 20.0, 30.0, 10.0, 20.0, 30.0],
                "qualitaetsfaktor": [1.0] * 6,
                "score_status": ["scorefähig"] * 6,
                "einheit": ["Anzahl"] * 6,
            }
        )
        catalog = pd.DataFrame(
            {
                "indikator_code": ["angebot", "belastung"],
                "higher_is_better": [True, False],
                "score_verwendung": ["ja", "ja"],
                "berechnungslogik": ["Test", "Test"],
            }
        )

        scored = compute_indicator_scores(values, catalog)
        angebot = scored[scored["indikator_code"].eq("angebot")].sort_values(
            "rohwert_numeric"
        )
        belastung = scored[
            scored["indikator_code"].eq("belastung")
        ].sort_values("rohwert_numeric")

        self.assertTrue(
            angebot["score_indikator_roh"].is_monotonic_increasing
        )
        self.assertTrue(
            belastung["score_indikator_roh"].is_monotonic_decreasing
        )
        self.assertTrue(scored["score_indikator_roh"].between(1, 100).all())

    def test_dimension_score_is_quality_weighted(self) -> None:
        indicator_scores = pd.DataFrame(
            {
                "gemeindeschluessel": ["1", "1"],
                "kommune": ["A", "A"],
                "kreis_region": ["R", "R"],
                "dimension": ["Bildung", "Bildung"],
                "indikator_code": ["schule", "kita"],
                "score_indikator_qualitaet": [80.0, 10.0],
                "qualitaetsfaktor": [1.0, 0.5],
            }
        )

        result = compute_dimension_scores(indicator_scores)

        self.assertEqual(len(result), 1)
        self.assertAlmostEqual(result.iloc[0]["dimensionsscore"], 60.0)
        self.assertEqual(result.iloc[0]["anzahl_indikatoren"], 2)

    def test_dominant_replacement_values_use_min_max_scale(self) -> None:
        values = pd.DataFrame(
            {
                "rohwert_numeric": [0.0] * 6 + [1.0, 2.0, 3.0, 4.0],
                "higher_is_better": [True] * 10,
            }
        )

        scores = _normalize_indicator(values)
        score_for_one = scores[values["rohwert_numeric"].eq(1.0)].iloc[0]

        self.assertAlmostEqual(score_for_one, 25.75)
        self.assertEqual(scores.min(), 1.0)
        self.assertEqual(scores.max(), 100.0)

    def test_missing_dimension_uses_nrw_average_for_ranking(self) -> None:
        dimension_scores = pd.DataFrame(
            {
                "gemeindeschluessel": ["1", "2", "2"],
                "kommune": ["A", "B", "B"],
                "kreis_region": ["R", "R", "R"],
                "dimension": ["Bildung", "Bildung", "Gesundheit"],
                "dimensionsscore": [80.0, 60.0, 40.0],
                "anzahl_indikatoren": [2, 2, 2],
                "durchschnitt_qualitaet": [1.0, 1.0, 1.0],
            }
        )
        communes = pd.DataFrame(
            {
                "gemeindeschluessel": ["1", "2"],
                "kommune": ["A", "B"],
                "kreis_region": ["R", "R"],
            }
        )

        completed = complete_dimension_scores_for_ranking(
            dimension_scores,
            communes,
            ["Bildung", "Gesundheit"],
        )
        filled = completed[
            completed["gemeindeschluessel"].eq("1")
            & completed["dimension"].eq("Gesundheit")
        ].iloc[0]

        self.assertEqual(filled["dimensionsscore"], 40.0)
        self.assertTrue(filled["wert_ist_nrw_durchschnitt"])

        ranking = compute_overall_scores(
            completed, {"Bildung": 5, "Gesundheit": 5}
        )
        self.assertEqual(len(ranking), 2)
        self.assertTrue(ranking["gesamtscore"].between(1, 100).all())

    def test_score_classes(self) -> None:
        self.assertEqual(score_class(80), "Sehr gut")
        self.assertEqual(score_class(65), "Gut")
        self.assertEqual(score_class(50), "Mittel")
        self.assertEqual(score_class(35), "Schwach")
        self.assertEqual(score_class(1), "Sehr schwach")


if __name__ == "__main__":
    unittest.main()
