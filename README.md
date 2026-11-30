# IFC-Kostenrechner

Semesterprojekt HS26 · Marc Siegfried und Severin Siegrist

Der IFC-Kostenrechner ermittelt Mengen für Wände, Fenster und Türen aus einer IFC4-Datei. Im Browser könnt ihr das 3D-Modell prüfen, Preise aus einem Katalog zuweisen und Varianten vergleichen. Ergebnisse lassen sich als Excel und PDF exportieren.

## Unter Windows einrichten

Für die einmalige Einrichtung braucht ihr **Python 3.12 (64 Bit)** und eine Internetverbindung zum Herunterladen der Bibliotheken. Öffnet PowerShell im Projektordner, in dem [`Main.py`](Main.py) liegt. Prüft mit `python --version`, dass PowerShell Python 3.12 verwendet.

```powershell
python -m venv .venv-machbarkeit
.\.venv-machbarkeit\Scripts\python.exe -m pip install streamlit==1.67.0 ifcopenshell==0.9.0 shapely==2.2.0 openpyxl==3.1.5 reportlab==5.1.2
Invoke-WebRequest -Uri "https://registry.npmjs.org/three/-/three-0.187.0.tgz" -OutFile ".\.venv-machbarkeit\three-0.187.0.tgz"
```

Three.js wird für die 3D-Ansicht aus dem heruntergeladenen Paket geladen. Beim ersten Start übernimmt die Anwendung die mitgelieferte [`Standardpreiskatalog.xlsx`](Standardpreiskatalog.xlsx) in die lokale `Materials.db`. Eigene Kataloge werden ebenfalls in dieser Datenbank gespeichert. Ein vorhandener Standardkatalog bleibt bei späteren Starts erhalten.

## Starten und stoppen

- Doppelklick auf [`Start.bat`](Start.bat). Die Anwendung öffnet sich unter [http://127.0.0.1:8510](http://127.0.0.1:8510).
- Doppelklick auf [`Stopp.bat`](Stopp.bat), um den mit `Start.bat` gestarteten Server zu beenden. Speichert eure Kalkulation vorher, wenn ihr sie weiterbearbeiten möchtet.

Alternativ könnt ihr die Anwendung in PowerShell starten. Öffnet die angezeigte Adresse im Browser und beendet den Server mit **Strg+C**.

```powershell
.\.venv-machbarkeit\Scripts\python.exe -B -m streamlit run Main.py --server.address 127.0.0.1
```

## Eine Kalkulation erstellen

1. Wählt oben eine **IFC4-Datei**. Über **Modelldetails anzeigen** seht ihr die Bauteiltabelle und könnt Wandzuordnungen korrigieren.
2. Wählt rechts den **Preiskatalog für alle Varianten**. Öffnet eine Kostenposition, wählt ein Material oder System und gebt bei Bedarf einen Sonderpreis ein. Das Grundstück wird als Pauschale erfasst.
3. Legt unter **Variante anlegen oder kopieren** eine neue Variante an oder kopiert die aktive Variante. Mit **Variantenvergleich anzeigen** seht ihr die Beträge nebeneinander.
4. Unter **Projekt speichern oder öffnen** könnt ihr den Preisstand, die Varianten und Wandzuordnungen als JSON speichern. Beim Wiederöffnen wählt ihr die Projektdatei und die zugehörige IFC-Datei separat aus.
5. Unter **Ergebnisse exportieren** wählt ihr eine oder mehrere Varianten und ladet Excel oder PDF herunter.

## Mengen und Kosten

Die Anwendung übernimmt brauchbare Flächen aus der IFC-Datei. Bei fehlenden Flächen versucht sie eine geometrische Nachberechnung für senkrechte Wände mit rechteckigem Grundriss und für rechteckige Fenster. Wandöffnungen werden dabei einmal abgezogen. Die Herkunft der Menge steht in den Modelldetails. Nicht bestimmbare Mengen und fehlende Preise bleiben offen. Die bekannten Teilkosten erscheinen als unvollständige Zwischensumme.

Die Kalkulation verwendet Netto-Einheitspreise in CHF. Positionsbeträge und Mehrwertsteuerbetrag werden auf fünf Rappen gerundet. Der anfängliche Mehrwertsteuersatz von **8,1 %** ist im Programm einstellbar.

## Dateien im Repository

Der Programmcode und `Standardpreiskatalog.xlsx` dienen als gemeinsame Grundlage. Die Python-Umgebung, `Materials.db`, IFC-Dateien, gespeicherte Projekte und erzeugte Exporte sind lokale Arbeitsdaten. Über **Katalog verwalten** lassen sich eigene Kataloge als `.db` speichern und separat weitergeben.
