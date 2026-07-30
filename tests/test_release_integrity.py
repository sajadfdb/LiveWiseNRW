import json
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
RELEASE = ROOT / "data" / "release"


class ReleaseIntegrityTests(unittest.TestCase):
    def test_recorded_integrity_checks_are_successful(self) -> None:
        result = json.loads(
            (RELEASE / "integritaetspruefung.json").read_text(encoding="utf-8")
        )

        self.assertEqual(result["status"], "ok")
        self.assertEqual(result["failures"], [])
        self.assertTrue(all(result["checks"].values()))
        self.assertEqual(result["counts"]["raw_sources"], 31)
        self.assertEqual(result["counts"]["municipalities"], 396)
        self.assertEqual(result["counts"]["indicators"], 33)
        self.assertEqual(result["counts"]["indicator_values"], 396 * 33)
        self.assertEqual(result["counts"]["sqlite_foreign_key_violations"], 0)


if __name__ == "__main__":
    unittest.main()
