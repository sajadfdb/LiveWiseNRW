import unittest

from dashboard_app.data_loader import (
    load_communes,
    load_indicator_catalog,
    load_indicator_values,
    load_neighbor_distances,
    load_subscription_plans,
)


class DataIntegrationTests(unittest.TestCase):
    def test_dashboard_release_is_complete(self) -> None:
        communes = load_communes()
        values = load_indicator_values()
        catalog = load_indicator_catalog()

        self.assertEqual(communes["gemeindeschluessel"].nunique(), 396)
        self.assertEqual(len(communes), 396)
        self.assertFalse(
            communes[
                ["repr_latitude", "repr_longitude", "einwohnerzahl"]
            ].isna().any().any()
        )
        self.assertEqual(
            len(values),
            values["gemeindeschluessel"].nunique()
            * catalog["indikator_code"].nunique(),
        )
        self.assertTrue(
            {
                "rohwert",
                "rohwert_numeric",
                "qualitaetsfaktor",
                "datenqualitaetsstatus",
                "score_status",
            }.issubset(values.columns)
        )

    def test_neighbor_and_subscription_data_are_available(self) -> None:
        distances = load_neighbor_distances()
        plans = load_subscription_plans()

        self.assertFalse(distances.empty)
        self.assertTrue(
            distances["distanzgewicht"].between(0, 1).all()
        )
        self.assertFalse(plans.empty)
        self.assertIn("target_user_type", plans.columns)


if __name__ == "__main__":
    unittest.main()
