# LiveWise NRW Dashboard Release

Dieser Ordner enthält die aufgeräumte Übergabeversion der vorbereiteten Dashboard-Datenbasis. Er ist für die spätere Tool-Entwicklung gedacht. Die Rohdaten und Arbeits-/Validierungsdateien bleiben außerhalb dieses Ordners unverändert erhalten.

Wichtig für das Ranking-Backend: Dieser Ordner enthält weiterhin prototypische Score- und Dashboard-Exports. Sie sind hilfreich für Validierung, UI-Entwürfe und methodische Nachvollziehbarkeit, aber nicht die kanonische relationale Backend-Datenbasis. Für dynamische Rankings ohne vorberechnete finale Scores ist `data/processed/backend_ready` maßgeblich.

## Empfohlene Kerndateien für das Tool

| Datei | Zweck |
|---|---|
| `dashboard_kommunen_final_v2.csv` | zentrale kommunale Übersicht mit Scores, Datenqualität und Kontextmerkmalen |
| `dashboard_indikatoren_long_v2.csv` | langer Indikatordatensatz für Detailansichten, Diagramme und Drill-downs |
| `dashboard_metadata_v2.json` | Metadaten zur Datenbasis, Dimensionen, Qualitätsklassen und Abdeckung |
| `finale_indikatorliste_v2.csv` | fachliche Beschreibung der verwendeten Indikatoren |
| `all_context_indicators_long.csv` | erweiterter Long-Datensatz inklusive Kontextindikatoren |
| `all_context_indicators_long.metadata.json` | Metadaten zu den Kontextindikatoren |
| `user_profile_weights_v2.json` | definierte Nutzerprofile und Gewichtungen |
| `personalized_scores_standard_v2.csv` | Profilscore für das Standardprofil |
| `personalized_scores_familie_v2.csv` | Profilscore für Familien |
| `personalized_scores_berufseinsteiger_v2.csv` | Profilscore für Berufseinsteiger |
| `personalized_scores_preisbewusst_v2.csv` | Profilscore für preisbewusste Nutzer |
| `personalized_scores_gesundheitsfokus_v2.csv` | Profilscore mit Gesundheitsfokus |
| `kommune_vergleichsalternativen_v2.csv` | alternative Kommunenvorschläge für Vergleichs- und Explorationsfunktionen |

## Optionale Nachbarschaftsdateien

Diese Dateien können genutzt werden, wenn der Prototyp den Nachbarschaftseinfluss sichtbar machen soll. Die Logik basiert auf Luftliniendistanzen und ist keine Fahrzeit- oder Routingberechnung.

| Datei | Zweck |
|---|---|
| `dashboard_kommunen_final_mit_nachbarschaft.csv` | kommunale Übersicht inklusive Nachbarschaftseinfluss |
| `personalized_scores_standard_mit_nachbarschaft.csv` | Standardprofil mit Nachbarschaftseinfluss |
| `personalized_scores_familie_mit_nachbarschaft.csv` | Familienprofil mit Nachbarschaftseinfluss |
| `personalized_scores_berufseinsteiger_mit_nachbarschaft.csv` | Berufseinsteigerprofil mit Nachbarschaftseinfluss |
| `personalized_scores_preisbewusst_mit_nachbarschaft.csv` | preisbewusstes Profil mit Nachbarschaftseinfluss |
| `personalized_scores_gesundheitsfokus_mit_nachbarschaft.csv` | Gesundheitsprofil mit Nachbarschaftseinfluss |
| `nachbarschaft_scores_long.csv` | Long-Datensatz der Nachbarschaftsscores je Kommune und Dimension |
| `nachbarschaftseinfluss_metadata.json` | methodische Metadaten zur Nachbarschaftslogik |
| `kommune_nachbarschaft_distanzen.csv` | Distanzbeziehungen zwischen Kommunen |

## Nutzungshinweis

Für eine erste Vaadin-/Spring-Boot-Anwendung sollten zunächst die Kerndateien geladen werden. Die Nachbarschaftsdateien sind optional und sollten im UI klar als prototypische Näherung gekennzeichnet werden.

Die wichtigsten Einschränkungen bleiben:

- Bildung und Gesundheit sind der belastbare Kern.
- Wohnen, Arbeit, Mobilität und Versorgung sind Orientierungsebenen mit Warnhinweisen.
- Digitalisierung, Sicherheit und Umwelt enthalten Kontext- beziehungsweise abgeleitete Werte und dürfen nicht unkommentiert als direkte Kommunalwerte dargestellt werden.
- Freizeit ist weiterhin keine belastbare Rankingdimension.
- Nachbarschaftseinfluss ist keine Fahrzeit- oder Routinglogik.
