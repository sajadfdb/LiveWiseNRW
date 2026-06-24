"""Zentrale Einstellungen fuer die Dashboard-App.

Alle Pfade und fachlichen Grundeinstellungen stehen an einer Stelle. Dadurch
muss man nicht in mehreren Dateien suchen, wenn spaeter Datenpfade,
Dimensionen oder Standardwerte angepasst werden.
"""

from pathlib import Path


# Projektwurzel: zwei Ebenen ueber dieser Datei liegt der Repository-Ordner.
PROJECT_ROOT = Path(__file__).resolve().parents[1]

# Die App nutzt die vorbereitete Dashboard-Uebergabeschicht. Wichtig:
# Die Score-Berechnung verwendet daraus die Rohwerte, nicht die vorberechneten
# Score-Spalten. So bleibt die Logik live-datenfaehig.
DATA_DIR = PROJECT_ROOT / "data" / "processed" / "dashboard_release"

INDICATOR_VALUES_FILE = DATA_DIR / "dashboard_indikatoren_long_v2.csv"
INDICATOR_CATALOG_FILE = DATA_DIR / "finale_indikatorliste_v2.csv"
COMMUNE_FILE = DATA_DIR / "dashboard_kommunen_final_v2.csv"
COMMUNE_COORDINATE_FILE = DATA_DIR / "dashboard_kommunen_final_mit_nachbarschaft.csv"
NEIGHBOR_DISTANCE_FILE = DATA_DIR / "kommune_nachbarschaft_distanzen.csv"


# Diese Dimensionen duerfen im Dashboard als Ranking-Faktoren erscheinen.
# Die fachliche Qualitaet ist unterschiedlich; die Hinweise werden in der UI
# angezeigt, damit keine Scheingenauigkeit entsteht.
DIMENSION_NOTES = {
    "Bildung": "voll nutzbar",
    "Gesundheit": "voll nutzbar",
    "Wohnen": "bedingt nutzbar",
    "Arbeit": "bedingt nutzbar",
    "Mobilitaet": "bedingt nutzbar",
    "Mobilität": "bedingt nutzbar",
    "Versorgung": "bedingt nutzbar",
    "Digitalisierung": "Kontextwert",
    "Sicherheit": "Kontextwert",
    "Umwelt": "Kontextwert",
    "Freizeit": "nicht belastbar",
    "Demografie/Integration": "Kontextwert",
}


# Standardpraeferenzen auf der Nutzer-Skala 1-10.
# Diese Werte sind keine Stadt-Scores. Sie sagen nur, wie wichtig ein Faktor
# fuer die Person ist.
DEFAULT_PREFERENCES = {
    "Bildung": 7,
    "Gesundheit": 7,
    "Wohnen": 6,
    "Arbeit": 6,
    "Mobilität": 5,
    "Versorgung": 5,
    "Digitalisierung": 3,
    "Sicherheit": 3,
    "Umwelt": 3,
    "Freizeit": 1,
    "Demografie/Integration": 1,
}


# Farben fuer Scoreklassen. PyDeck erwartet RGB-Listen.
SCORE_CLASS_COLORS = {
    "Sehr gut": [35, 168, 75],
    "Gut": [130, 201, 30],
    "Mittel": [245, 196, 0],
    "Schwach": [245, 132, 31],
    "Sehr schwach": [232, 57, 57],
}
