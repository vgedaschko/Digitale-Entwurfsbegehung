# Messwerkzeug Einzel-Features

Misst je Standpunkt die GPU-Zeit mit allen Features (Grundwert) und mit jeweils einem umgelegten Schalter, und macht dazu ein Bild vom selben Standpunkt.

## Dateien
- `augen_feat.py`: läuft im Editor-Stream (Start-Begehung.ps1 mit `-Befehle 'py <pfad>/augen_feat.py'`), Umgebungsvariable `AUGENTAG` = Name des Laufs. Liest `feat_plan.json` aus `MESSORDNER` (Standard `%TEMP%/begehung_messung`).
- `warte_feat.sh <tag>`: wartet, bis der Stream läuft, gibt mit `augen_los.txt` den Start frei und wartet auf `augen_fertig.txt`. Danach den Stream beenden, sonst bleibt die Logdatei gesperrt und der nächste Start schlägt fehl.
- `feat_auswerten.py <ordner>` (mit QGIS-Python, braucht PIL): Kosten = Grundwert minus Schalter aus, Vergleichsbilder (mit | ohne | Unterschied).
- `profil_lesen.py <Unreal-Stream.log>`: wertet `ProfileGPU` je Pass aus (Schritte mit `"profil": true`).
- `zoom.py`: Ausschnitt zweier Bilder untereinander.

## Plan (`feat_plan.json`)
- `features`: je `name`, `aus` (Aktionen), `an` (Rücksetzen). Aktionen: `cmd:<konsole>`, `hide:<gruppe>`, `show:<gruppe>`, `py:<ausdruck>` (mit `unreal`, `pc`, `welt()`, `komps(gruppe, klasse)`). Gruppen sind Actor-Tags `feat_<gruppe>` aus 06.
- `punkte`: Auswahl der Standpunkte (fahrbahn_nord, fahrbahn_sued, gehweg_ost_nord, gehweg_west_nord, gehweg_ost_sued, bord_nah, pflaster_nah).
- `bilder: true`: nur Bilder, Spiel je Standpunkt pausiert (Wind und Schatten gleich), keine Zeitmessung. Ohne Pause sind Unterschiedsbilder wegen Wind unbrauchbar.
- GPU-Zeit: `csvprofile` je Schritt; CSV in `Entwurfsbegehung/Saved/Profiling/CSV`, Spalte GPUTime, Reihenfolge = Schrittfolge. Vor jedem Lauf alte CSVs wegräumen.

Schalter wirken nur zur Laufzeit; Mobility lässt sich so nicht umstellen (bleibt Movable).
