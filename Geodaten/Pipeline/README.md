# Geodaten-Pipeline Reherweg Hameln

Vier Skripte bauen aus offenen LGLN-Daten und OpenStreetMap das Umfeld für die Begehung. Jeder Schritt lässt sich einzeln wiederholen; Rohdaten und Zwischenstände liegen in `Rohdaten`, `Aufbereitet` und `Blender` (nicht im Git, siehe `.gitignore`).

| Schritt | Programm | Aufruf | Ergebnis |
|---|---|---|---|
| 1 Daten aufbereiten | QGIS-Python | `"C:\Program Files\QGIS 4.2.3\bin\python-qgis.bat" 01_daten_aufbereiten.py` (einzeln: `lod2`, `baeume`, `flaechen`) | Gelände 1 m/4 m, Luftbilder, Flächen (Fahrbahn, Gehweg, Wege, Grünstreifen), Bodenmaske, Bäume, LoD2-Gebäude |
| 2 Meshes | QGIS-Python | `python-qgis.bat 02_meshes_erzeugen.py` | OBJ: Gelände B/C, Fahrbahn, Bordstein (13 cm), Gehweg (12 cm), Wege |
| 3 Blender | Blender 5.3 | `blender.exe -b --factory-startup --python 03_blender_quartier.py` | `Blender/Quartier_Reherweg.blend`, FBX je Teil in `Blender/Export` |
| 4 Unreal | UE 5.8 | `UnrealEditor-Cmd.exe Entwurfsbegehung.uproject -run=pythonscript -script=…/04_unreal_aufbauen.py` | `/Game/Hameln`: Nanite-Meshes, Materialien, Karte `Begehung_Reherweg` |

## Koordinaten

- Nullpunkt E 523 300 / N 5 774 800 (ETRS89/UTM 32N), Höhe H0 = 66,22 m NHN (DGM am Nullpunkt). Alles in `Aufbereitet/ursprung.json`.
- Unreal: X = Ost, Y = Süd, Z = Höhe über H0, Zentimeter. Ein Entwurfsmodell aus Revit/IFC wird mit demselben Nullpunkt exportiert und passt dann ohne Verschieben.

## Zonen

- A (Grundstück, 150 × 150 m): später Handarbeit (Außenanlagen aus dem Entwurf).
- B (Quartier, 600 × 600 m): Gelände 1 m, Straßenraum mit Bordstein, LoD2-Gebäude, Bäume aus DOM − DGM.
- C (Kulisse, 2 × 2 km): Gelände 4 m mit Luftbild, LoD2-Gebäude.

## Quellen und Pflichtangaben

- © GeoBasis-DE/LGLN 2026, CC BY 4.0: DGM1, DOM1 (2016), DOP20 (09.03.2025), 3D-Gebäudemodelle LoD2 (Stand 06/2024), ALKIS tatsächliche Nutzung. Daten geändert (zugeschnitten, umgerechnet).
- © OpenStreetMap-Mitwirkende, ODbL: Straßenachsen und Wege.
- Bäume (Megaplants), Oberflächen (Quixel Megascans): Fab, kostenlose Inhalte unter der Fab-Standardlizenz.

## Bekannte Grenzen

- Bäume aus dem Oberflächenmodell von 2016: neuere Fällungen oder Pflanzungen fehlen.
- ALKIS kennt keine Trennung Fahrbahn/Gehweg; die Fahrbahnbreite kommt aus OSM (Breite oder Standard je Straßenklasse), Grünstreifen aus dem Märzluftbild. Stellen mit Abweichung im Begehungsbereich bei Bedarf von Hand nachziehen.
- LoD2-Gebäude haben keine Fassadentexturen; die Kulisse ist bewusst neutral.
