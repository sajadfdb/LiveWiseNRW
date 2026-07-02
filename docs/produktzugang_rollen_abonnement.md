# Produktzugang, Rollen und Abonnement

## Ziel

LiveWise NRW trennt fachliche Rollen von wirtschaftlichem Zugang.
Die Rolle steuert, welche Standortfaktoren im Ranking wichtig sind.
Der Zugang steuert, ob eine Nutzergruppe das Tool verwenden darf.

## Rollenlogik

Im Streamlit-Prototyp wird die Rolle beim Einstieg ausgewählt und danach in der Seitenleiste weiter angepasst.
Die vorhandenen Präferenz-Slider bleiben bewusst sichtbar, damit Nutzer die Startwerte überschreiben können.

## Abonnementlogik

Für Beratungsinstitutionen ist ein Abonnement vorgesehen, damit das Projekt wirtschaftlich begründet werden kann.
Die Dashboard-Übergabeschicht enthält dafür `subscription_plans.csv` mit diesen Planarten:

- Private Demo: kostenfreie Orientierung und Präsentation.
- Beratungsabo Basis: kleiner Organisationszugang.
- Beratungsabo Team: erweiterter Organisationszugang.
- Campus-/Projekt-Demo: nicht-kommerzielle Nutzung für Lehre und Abgabe.

Der Prototyp prüft den Abo-Status nur innerhalb der aktuellen Streamlit-Session.
Für eine echte Anwendung müssten Authentifizierung, Organisationen, Zahlungsstatus und Rechnungen über ein Backend beziehungsweise einen Zahlungsanbieter angebunden werden.

## Nicht vermischen

Abos, Nutzerkonten und Organisationen dürfen nicht in die Score-Berechnung einfließen.
Sie regeln nur Zugriff und Produktnutzung.
Die Rankings bleiben aus neutralen Indikatorwerten, Rollen-Defaults und Nutzergewichtungen berechnet.
