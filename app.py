"""Startpunkt der LiveWise-NRW-Dashboard-App.

Diese Datei ist absichtlich sehr klein. Sie sorgt nur dafuer, dass Streamlit
die eigentliche App aus dem Paket `dashboard_app` startet.
"""

from dashboard_app.app import main


if __name__ == "__main__":
    main()
