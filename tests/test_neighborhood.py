import unittest

import pandas as pd

from dashboard_app.neighborhood import (
    blend_own_and_neighbor_scores,
    compute_neighbor_dimension_scores,
)


class NeighborhoodTests(unittest.TestCase):
    def test_neighbor_score_respects_distance_and_quality(self) -> None:
        dimension_scores = pd.DataFrame(
            {
                "gemeindeschluessel": ["1", "2", "3"],
                "kommune": ["A", "B", "C"],
                "kreis_region": ["R", "R", "R"],
                "dimension": ["Bildung"] * 3,
                "dimensionsscore": [50.0, 80.0, 20.0],
                "anzahl_indikatoren": [2, 2, 2],
                "durchschnitt_qualitaet": [1.0, 1.0, 0.5],
            }
        )
        distances = pd.DataFrame(
            {
                "gemeindeschluessel_basis": ["1", "1"],
                "gemeindeschluessel_nachbar": ["2", "3"],
                "distanzgewicht": [1.0, 0.5],
                "distanz_km": [5.0, 15.0],
            }
        )

        neighbors = compute_neighbor_dimension_scores(
            dimension_scores, distances
        )
        result = neighbors.iloc[0]

        self.assertAlmostEqual(result["nachbarschaft_score"], 68.0)
        self.assertAlmostEqual(result["nachbarschaft_qualitaet"], 0.83)
        self.assertEqual(result["anzahl_nachbarn"], 2)

    def test_blending_limits_influence_by_data_quality(self) -> None:
        own = pd.DataFrame(
            {
                "gemeindeschluessel": ["1"],
                "kommune": ["A"],
                "kreis_region": ["R"],
                "dimension": ["Bildung"],
                "dimensionsscore": [50.0],
                "anzahl_indikatoren": [2],
                "durchschnitt_qualitaet": [1.0],
            }
        )
        neighbors = pd.DataFrame(
            {
                "gemeindeschluessel": ["1"],
                "dimension": ["Bildung"],
                "nachbarschaft_score": [80.0],
                "gewicht_summe": [1.0],
                "distanzgewicht_summe": [1.0],
                "anzahl_nachbarn": [1],
                "durchschnittliche_distanz_km": [5.0],
                "nachbarschaft_qualitaet": [0.5],
            }
        )

        blended = blend_own_and_neighbor_scores(own, neighbors, 20)

        self.assertAlmostEqual(blended.iloc[0]["dimensionsscore"], 53.0)
        self.assertEqual(
            blended.iloc[0]["scorequelle"],
            "eigener Wert plus Nachbarschaft",
        )


if __name__ == "__main__":
    unittest.main()
