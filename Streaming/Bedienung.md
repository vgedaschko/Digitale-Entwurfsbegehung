# Entwurfsbegehung starten und bedienen

## Starten

Doppelklick auf `Begehung-starten.cmd`. Das Fenster bleibt offen, solange die Begehung läuft; **Strg+C** beendet Unreal und den Server.

Beim Start wird angezeigt:

- **Begehung:** die Adresse für alle Zuschauer.
- **Moderation:** dieselbe Adresse mit Moderationscode. Wer sie öffnet, kann die Steuerung jederzeit an sich ziehen. Der Code wird bei jedem Start neu erzeugt. Der Browser öffnet automatisch mit dieser Adresse.

Optionen (an `Begehung-starten.cmd` anhängen):

| Option | Wirkung |
| --- | --- |
| `-Heimnetz` | Andere Geräte im selben Netz (Laptop, Tablet) können zusehen. Windows fragt beim ersten Mal nach einer Firewall-Freigabe für Node.js. |
| `-Karte /Game/...` | Andere Karte starten. Standard ist die Hameln-Karte (Reherweg); die Scheeßel-Gartenkarte startet mit `-Karte /Game/Scheessel_Garten/Gartenrundgang`. |
| `-FSR` | AMD FSR 4 statt Unreals TSR als Kantenglättung (volle Auflösung). |
| `-Streamprofil 20Mbit` | Höhere Bildqualität, braucht mehr Bandbreite. Standard ist 15 Mbit/s je Browser. |
| `-AdaptiverPuffer` | Für unruhige Verbindungen: Der Browser puffert etwas länger, dafür weniger Ruckler. |
| `-OhneBrowser` | Startet ohne den Browser zu öffnen. |

## Steuerung

- In das Bild klicken, mit der Maus umsehen, **W/A/S/D** gehen, **Umschalt** rennen, **Leertaste** springen, **C** knien, **X** liegen, **Esc** gibt den Mauszeiger frei.
- Oben in der Mitte zeigt eine Leiste, wer steuert. Wer zuerst kommt, steuert.
- Zuschauer klicken **Steuerung anfordern**. Die steuernde Person sieht die Anfrage und klickt **Abgeben** oder **Ablehnen**.
- Die Moderation kann mit **Steuerung übernehmen** jederzeit übernehmen und Anfragen ebenfalls beantworten.
- Schließt die steuernde Person ihr Fenster, geht die Steuerung an die nächste Anfrage oder an den am längsten verbundenen Zuschauer.
- Ein Klick auf den eigenen Namen in der Leiste ändert den Anzeigenamen.

## Wie die Steuerung abgesichert ist

Der Begehungsserver vergibt die Steuerung und gibt dem steuernden Browser eine signierte Steuerungsmarke. Unreal nimmt Maus- und Tastatureingaben nur von dem Browser an, der die jüngste gültige Marke vorgelegt hat (Modul `Entwurfsbegehung/Source/.../Steuerungsfilter.cpp`). Ein manipulierter Zuschauer-Browser kann also nicht mitsteuern. Beim Wechsel löst Unreal alle Tasten, die die vorherige Person noch gedrückt hielt, damit die Figur nicht weiterläuft.

## Technik

- Unreal Engine 5.8.4 mit Pixel Streaming 2, Video H.264 über den AMD-Encoder, 1920 × 1080, 60 Bilder/s, höchstens 15 Mbit/s je Browser.
- Epic Pixel Streaming Infrastructure UE5.8-0.1.0 (wird beim ersten Start in `Laufzeit/` geladen und per SHA-256 geprüft).
- Motion Blur, chromatische Aberration und Filmkörnung sind für den Stream aus.
- Bis zu 8 Browser gleichzeitig (`Sitzung.json`). Ohne Weiterleitungsserver sendet der Rechner jedem Browser einen eigenen Videostrom; im Heimnetz ist das unkritisch, über das Internet übernimmt das später der Mietserver.
- Protokolle: `Laufzeit/Unreal-Stream.log`, `Laufzeit/Begehungsserver.log`.

Der Player zeigt unten links den Quellenvermerk „© GeoBasis-DE/LGLN · CC BY 4.0 · Daten geändert“.
