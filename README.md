# IFC-Kostenrechner

Semesterprojekt HS26 · Marc Siegfried und Severin Siegrist

Der IFC-Kostenrechner ermittelt Mengen für Wände, Fenster und Türen aus einer IFC4-Datei. Im Browser könnt ihr das 3D-Modell prüfen, Preise aus einem Katalog zuweisen und Varianten vergleichen. Ergebnisse lassen sich als Excel und PDF exportieren.

## Unter Windows einrichten

Für die einmalige Einrichtung braucht ihr **Python 3.12 (64 Bit)** und eine Internetverbindung. Öffnet PowerShell im Projektordner, in dem [`Main.py`](Main.py) liegt. Prüft mit `python --version`, dass PowerShell Python 3.12 verwendet.

```powershell
python -m venv .venv
$venvPrefix = '\\?\' + (Resolve-Path -LiteralPath '.venv').ProviderPath
.\.venv\Scripts\python.exe -m pip install --prefix $venvPrefix -r requirements.txt
Invoke-WebRequest -Uri "https://registry.npmjs.org/three/-/three-0.187.0.tgz" -OutFile ".\.venv\three-0.187.0.tgz"
```

Der Installationspfad mit `\\?\` funktioniert auch in tief verschachtelten Windows-Ordnern. Die App und die Entwicklungswerkzeuge verwenden dieselbe Umgebung. Wählt im Editor `.venv\Scripts\python.exe` als Python-Interpreter. Der Ordner `.venv` wird lokal eingerichtet und ist von Git ausgeschlossen.

Three.js wird für die 3D-Ansicht aus dem heruntergeladenen Paket geladen. Beim ersten Start übernimmt die Anwendung die mitgelieferte [`Standardpreiskatalog.xlsx`](Standardpreiskatalog.xlsx) in die lokale `Materials.db`. Eigene Kataloge werden ebenfalls in dieser Datenbank gespeichert. Ein vorhandener Standardkatalog bleibt bei späteren Starts erhalten.

## Starten und stoppen

- Doppelklick auf [`Start.bat`](Start.bat). Die Anwendung öffnet sich unter [http://127.0.0.1:8510](http://127.0.0.1:8510).
- Doppelklick auf [`Stopp.bat`](Stopp.bat), um den mit `Start.bat` gestarteten Server zu beenden. Bestätigte Eingaben werden automatisch gespeichert.

Alternativ könnt ihr die Anwendung in PowerShell starten. Öffnet die angezeigte Adresse im Browser und beendet den Server mit **Strg+C**.

```powershell
.\.venv\Scripts\python.exe -B -m streamlit run Main.py --server.address 127.0.0.1
```

## Eine Kalkulation erstellen

1. Unter **Projekte** öffnet ihr ein bestehendes Projekt oder erfasst Nummer und Namen eines neuen Projekts. Ein Klick auf das Projektfeld öffnet das Projekt. Es bleibt offen, wenn ihr zur Projektliste zurückkehrt. In der Kopfzeile enthält **App-Einstellungen** den Standard-MwSt.-Satz für neue Projekte. Den Satz des offenen Projekts könnt ihr dort unter **Projektdaten** ändern. Zwischen den Arbeitsschritten wechselt ihr im linken Balken.
2. Unter **Grundlagen** wählt ihr links den **Preiskatalog** für alle Varianten. Ihr könnt den mitgelieferten Standard verwenden oder mit **Neuer Katalog** eigene Kataloge erstellen, kopieren und in der App bearbeiten. Beim Wechsel seht ihr, welche Zuweisungen und Sonderpreise übernommen werden. Entscheidend sind Kostenposition, Material-ID und Einheit.
3. Rechts auf derselben Seite importiert ihr das **IFC-Modell** einmalig. Die App speichert es lokal und öffnet es beim nächsten Besuch mit dem Projekt.
4. Unter **Kosten** öffnet ihr links eine Position und wählt ein Material oder System. Das Grundstück ist ein Pauschalpreis und beginnt bei CHF 0. Mit **＋** erstellt ihr Varianten mit eigenen Werten oder kopiert die Werte einer bestehenden Variante. Der Viewer rechts hebt die ausgewählten Flächen hervor. Wenn die IFC-Seite einer Wand offen ist, zeigt er die möglichen Flächen und einen Hinweis. Über Geschoss- und Elementfilter grenzt ihr die Ansicht ein.
5. Im **Variantenvergleich** blendet ihr Varianten über die Reiter ein und aus. Ein grünes Quadrat steht für vollständige, ein oranges für unvollständige Beträge. Unten steht, was noch fehlt.
6. Unter **Export** wählt ihr die Varianten über die Reiter und ladet sie als Excel oder PDF herunter. **PDF zusammen** liefert ein Dokument mit allen ausgewählten Varianten, **PDF einzeln** ein ZIP mit einem Dokument pro Variante.

## Mengen und Kosten

Die Anwendung übernimmt brauchbare Flächen aus der IFC-Datei. Bei fehlenden Flächen versucht sie eine geometrische Nachberechnung für senkrechte Wände mit rechteckigem Grundriss und für rechteckige Fenster. Wandöffnungen werden dabei einmal abgezogen. Die Herkunft der Menge steht in den Modelldetails. Die Klassifizierung als Innen- oder Aussenwand folgt der IFC-Eigenschaft `IsExternal`. Fehlende Zuordnungen, nicht bestimmbare Mengen und fehlende Preise bleiben offen. Die bekannten Teilkosten erscheinen als unvollständige Zwischensumme.

Die Kalkulation verwendet Einheitspreise in CHF ohne MwSt. Positionsbeträge und Mehrwertsteuerbetrag werden auf fünf Rappen gerundet. Der anfängliche Mehrwertsteuersatz von **8,1 %** ist im Programm einstellbar.

## Dateien im Repository

Der Programmcode und `Standardpreiskatalog.xlsx` dienen als gemeinsame Grundlage. [`.streamlit/config.toml`](.streamlit/config.toml) legt die Farben und Rundungen der Oberfläche und das automatische Neuladen bei Codeänderungen fest. Der IFC-Viewer liegt im Ordner `viewer`.

`Materials.db` enthält die lokalen Preiskataloge. Im Ordner `.ifc-projekte` speichert die App Projekte, Projektmodelle und den Standard-MwSt.-Satz. Eigene IFC-Dateien könnt ihr zum Beispiel unter `.ifc-projekte/testmodelle` ablegen. Diese Arbeitsdaten sind von Git ausgeschlossen.
