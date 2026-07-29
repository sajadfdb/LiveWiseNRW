# Code- und Logikdokumentation LiveWise NRW

Dieses Dokument erklaert den Dashboard-Prototyp so, dass die Logik auch ohne
Programmierhintergrund nachvollziehbar ist.

## 1. Grundidee

Das Tool beantwortet die Frage:

> Welche Kommune passt am besten zu den Praeferenzen einer Nutzerin oder eines
> Nutzers?

Dafuer werden keine fertigen Gesamtscores aus den Daten uebernommen. Stattdessen
berechnet die App die Scores beim Start neu aus den Basisdaten.

Das ist wichtig, weil das Tool theoretisch mit Live-Daten funktionieren soll.
Wenn spaeter neue Datenquellen angeschlossen werden, kann dieselbe Logik erneut
ausgefuehrt werden.

## 2. Wichtigste Dateien

| Datei | Aufgabe |
|---|---|
| `app.py` | Startet die Streamlit-App |
| `dashboard_app/app.py` | Baut die Oberflaeche: Sidebar, Karte, Ranking, Detailbereich |
| `dashboard_app/data_loader.py` | Laedt CSV-Dateien und bereitet Zahlenspalten technisch vor |
| `dashboard_app/scoring.py` | Berechnet Indikator-, Dimensions- und Gesamtscores |
| `dashboard_app/neighborhood.py` | Berechnet den Nachbarschaftseinfluss |
| `dashboard_app/visualizations.py` | Erstellt Karte, Balkendiagramm und Radar-Chart |
| `scripts/update_population_from_destatis.py` | Ergaenzt amtliche Einwohnerzahlen aus Destatis GV-ISys |
| `data/processed/dashboard_release/dashboard_indikatoren_long_v2.csv` | Basiswerte je Kommune und Indikator |
| `data/processed/dashboard_release/finale_indikatorliste_v2.csv` | Fachliche Beschreibung der Indikatoren |
| `data/processed/dashboard_release/kommune_nachbarschaft_distanzen.csv` | Nachbarschaftsbeziehungen und Distanzgewichte |
| `data/processed/dashboard_release/kommunen_basisdaten_2024.csv` | Einwohnerzahlen, Flaeche und Koordinaten je Kommune |

## 3. Datenfluss

```text
Basisdaten je Kommune und Indikator
        |
        v
Rohwerte je Indikator auf 1-100 normieren
        |
        v
Datenqualitaetsfaktor anwenden
        |
        v
Dimensionsscores je Kommune berechnen
        |
        v
Fehlende Ranking-Dimensionen neutral ergaenzen
        |
        v
Optional: Nachbarschaftsscore fuer das Ranking beimischen
        |
        v
Nutzerpraeferenzen 1-10 anwenden
        |
        v
Gesamtscore und Ranking anzeigen
        |
        v
Optional: Ranking nach Kommunengroesse filtern
```

## 4. Praeferenzen links im Dashboard

Die Praeferenzen sind Werte von 1 bis 10.

- 1 bedeutet: Dieser Faktor ist wenig wichtig.
- 10 bedeutet: Dieser Faktor ist sehr wichtig.

Diese Werte sind keine Stadt-Scores. Sie sagen nicht, ob eine Stadt gut oder
schlecht ist. Sie bestimmen nur, wie stark ein vorhandener Dimensionsscore in
den Gesamtscore eingeht.

Beispiel:

Wenn `Bildung = 10` und `Wohnen = 2`, dann zaehlt Bildung fuenfmal so stark wie
Wohnen.

Neben jeder Kategorie zeigt die App einen kleinen Info-Hinweis. Dieser erklaert,
welche Kennzahlen hinter der Kategorie stehen, zum Beispiel Schulen und Kitas
bei Bildung oder polizeiliche Faelle beim Sicherheitskontext.

## 5. Indikator-Score aus Rohwert

Jeder Indikator wird separat betrachtet. Beispiel:

- Schulen je 10.000 Einwohner
- Arbeitslosenquote
- Arztpraxen je 10.000 Einwohner

Die App vergleicht immer nur gleiche Indikatoren miteinander. Eine
Arbeitslosenquote wird also nicht mit Schulwerten verglichen.

### 5.1 Normierung auf 1 bis 100

Die Rohwerte werden zunaechst rechnerisch auf 0 bis 100 normiert und fuer die
Darstellung anschliessend auf 1 bis 100 abgebildet. So bleibt ein schlechtester
Randwert klar von einem fehlenden Wert unterscheidbar.

Die Formel ist:

```text
Score = (Rohwert - untere Grenze) / (obere Grenze - untere Grenze) * 100
```

Als untere und obere Grenze nutzt die App das 5%- und 95%-Quantil statt das
absolute Minimum und Maximum.

Warum?

Einzelne extreme Ausreisser sollen nicht die ganze Skala verzerren. Dadurch wird
die Bewertung stabiler und besser erklaerbar.

Wenn mindestens die Haelfte der Kommunen exakt denselben Wert besitzt, nutzt
die App stattdessen Minimum und Maximum. Das betrifft vor allem dominante
Ersatz- oder Kontextwerte. So wird verhindert, dass ein haeufiger Platzhalter
automatisch die Hoechstpunktzahl erhaelt und leicht abweichende echte Messwerte
an den unteren Skalenrand gedrueckt werden.

### 5.2 Richtung des Indikators

Manche hohe Werte sind gut:

- viele Schulen
- viele Aerzte
- viele Kita-Plaetze

Manche hohe Werte sind schlecht:

- hohe Arbeitslosenquote
- viele Arbeitslose je 1.000 Einwohner

In der Datei `finale_indikatorliste_v2.csv` steht in `higher_is_better`, ob ein
hoher Wert gut ist.

Wenn ein niedriger Wert besser ist, dreht die App den Score um:

```text
Score_neu = 100 - Score
```

## 6. Datenqualitaet

Nicht alle Werte sind gleich belastbar.

Beispiele:

- Direkte kommunale Werte sind sehr gut.
- Abgeleitete Werte sind etwas unsicherer.
- Kreiswerte, die auf Kommunen vererbt wurden, sind nur Kontextwerte.

Deshalb gibt es einen `qualitaetsfaktor`.

Die App rechnet:

```text
qualitaetsgewichteter Score = Indikator-Score * Qualitaetsfaktor
```

Ein direkter Wert mit Faktor 1,0 zaehlt voll. Ein vererbter Wert mit Faktor 0,6
zaehlt nur zu 60%.

## 7. Dimensionsscore

Mehrere Indikatoren bilden zusammen eine Dimension.

Beispiel Dimension Bildung:

- Schulen je 10.000 Einwohner
- Kitas je 10.000 Einwohner
- U3-Plaetze
- Ue3-Plaetze

Die App bildet daraus einen Durchschnitt:

```text
Dimensionsscore = Durchschnitt der qualitaetsgewichteten Indikator-Scores
```

Fehlende Werte werden nicht als 0 bewertet. Sie werden ausgelassen, damit
Datenluecken nicht automatisch zu schlechten Bewertungen werden.

## 7.1 Fehlende Dimensionen im Ranking

Die Daten sind nicht fuer jede Kommune gleich vollstaendig. Fuer die
Detailansicht zeigen wir diese Luecken offen: Wenn fuer eine Kommune keine
Dimension vorhanden ist, erscheint sie dort nicht als scheinbar harter Fakt.

Fuer das Ranking brauchen wir aber faire Vergleichbarkeit. Sonst koennte eine
Kommune mit wenigen vorhandenen, aber guten Dimensionen zu stark profitieren.

Deshalb gilt nur im Ranking:

```text
fehlender Dimensionsscore = NRW-Durchschnitt dieser Dimension
```

Das ist eine neutrale Ergaenzung:

- Die Kommune bekommt keinen kuenstlichen Vorteil.
- Die Kommune bekommt keine harte 0-Punkte-Strafe.
- Alle Kommunen werden ueber dieselben Dimensionen verglichen.

Diese Ergaenzung wird nicht in der Detailansicht als harter Stadtwert
dargestellt.

In der Detailansicht erscheinen trotzdem alle Dimensionen. Wenn ein echter
kommunaler oder vererbter Kontextwert vorhanden ist, wird er als
"Basis-/Kontextwert vorhanden" markiert. Wenn kein Wert vorhanden ist, wird der
NRW-Durchschnitt als neutraler Kontext angezeigt und entsprechend markiert.

## 7.2 Einwohnerzahlen

Einwohnerzahlen sind wichtig, weil viele Kennzahlen relativ berechnet werden,
zum Beispiel "Schulen je 10.000 Einwohner" oder "Arbeitslose je 1.000
Einwohner".

Die aktuelle Dashboard-Datei enthielt bei einigen Kommunen keine Einwohnerzahl.
Deshalb wurde eine amtliche Ergaenzungsdatei eingebunden:

```text
Quelle: Statistisches Bundesamt (Destatis), GV-ISys
Titel: Alle politisch selbständigen Gemeinden mit ausgewählten Merkmalen
Stichtag: 31.12.2024
```

Das Skript `scripts/update_population_from_destatis.py` erzeugt daraus
`kommunen_basisdaten_2024.csv` und aktualisiert die Einwohnerzahlen im
Dashboard-Release.

## 8. Nachbarschaftslogik

Manche Standortvorteile liegen nicht nur in der eigenen Kommune. Beispiel:

- Ein Krankenhaus in der Nachbarstadt kann praktisch erreichbar sein.
- Arbeitsmarktchancen koennen im Umfeld liegen.
- Mobilitaet und Versorgung wirken oft ueber Stadtgrenzen hinweg.

Die App nutzt dafuer die Datei `kommune_nachbarschaft_distanzen.csv`.

Die Distanzklassen sind:

| Distanzklasse | Entfernung | Gewicht |
|---|---:|---:|
| nah | 0-10 km | 1,0 |
| mittel | 10-20 km | 0,5 |
| erweitert | 20-30 km | 0,25 |

Zuerst berechnet die App einen gewichteten Nachbarschaftsscore:

```text
Nachbarschaftsscore =
Summe(Nachbar-Dimensionsscore * Distanzgewicht) / Summe(Distanzgewichte)
```

Dann wird dieser Wert mit dem eigenen Dimensionsscore gemischt.

Bei 20% Nachbarschaftseinfluss:

```text
kombinierter Dimensionsscore =
0,80 * eigener Dimensionsscore + 0,20 * Nachbarschaftsscore
```

Wichtig: Diese Logik basiert auf Luftlinie. Sie ist keine Fahrzeit- oder
Routingberechnung.

## 9. Gesamtscore

Der Gesamtscore entsteht aus den Dimensionsscores und den Praeferenzen:

```text
Gesamtscore =
Summe(Dimensionsscore * Nutzerpraeferenz) / Summe(Nutzerpraeferenzen)
```

Beispiel:

```text
Bildungsscore = 80, Praeferenz Bildung = 10
Wohnscore = 50, Praeferenz Wohnen = 5

Gesamtscore = (80*10 + 50*5) / (10+5) = 70
```

Karte und Top-10-Liste verwenden diesen personalisierten Gesamtscore.

### 9.1 Kommunengroessenfilter

Die Seitenleiste kann das Ranking auf Grossstaedte, Mittelstaedte oder kleinere
Kommunen begrenzen. Der Filter veraendert keine Indikator-, Dimensions- oder
Gesamtscores. Er grenzt nur die Vergleichsgruppe anhand der Einwohnerzahl ein
und vergibt die Rangnummern innerhalb dieser Gruppe neu.

## 10. Detailansicht einer Kommune

Wenn unten im Dashboard eine Kommune ausgewaehlt wird, zeigt die App:

- Rankingposition nach Nutzerpraeferenzen
- personalisierten Gesamtscore aus dem Ranking
- Einwohnerzahl
- Anzahl vorhandener Basiskennzahlen
- feste separate Dimensionsscores
- Vergleich zum NRW-Durchschnitt
- absolute Basiswerte je Indikator

Wichtig: Die Detailansicht ist bewusst nicht nach Nutzerpraeferenzen gewichtet.
Sie soll erklaeren, warum eine Stadt im Ranking landet. Deshalb zeigt sie die
festen kommunalen Basis-Scores und die konkreten Kennzahlen.

Die Tabelle der Basiswerte ist besonders wichtig fuer die Erklaerbarkeit. Dort
sieht man nicht nur einen Score, sondern auch die urspruengliche Kennzahl, zum
Beispiel "Arbeitslosenquote" oder "Schulen je 10.000 Einwohner".

## 11. Karte und Top-10-Liste

Die Karte zeigt nur die aktuell besten 10 Kommunen. Dadurch bleibt die Ansicht
uebersichtlich. Die Karte ist auf NRW zentriert; Scroll-Zoom ist deaktiviert.

Ein Klick auf einen Kartenpunkt oder auf einen Eintrag in der Top-10-Liste setzt
die Detailansicht auf diese Kommune.

## 12. Grenzen des Prototyps

Der Prototyp ist bewusst einfach gehalten.

- Die App ist lokal und hat keine persistente Authentifizierung oder
  Benutzerverwaltung.
- Die Daten werden aus CSV-Dateien gelesen.
- Die Nachbarschaftslogik nutzt Luftlinie statt Fahrzeit.
- Einige Dimensionen sind fachlich nur eingeschraenkt belastbar.
- Fuer manche Dimensionen werden fehlende kommunale Werte als neutraler
  NRW-Kontext angezeigt, nicht als harter Stadtwert.
- Die App ist ein Demonstrator, kein finales Produktivsystem.

Trotzdem bildet sie die zentrale fachliche Logik ab: dynamische Scoreberechnung,
Nutzerpraeferenzen, Nachbarschaftseinfluss, Ranking und transparente
Detailansicht.
