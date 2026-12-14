# LaserForge

Desktop-App für Gravurgrafiken: Format in cm, Ausgabe in 300/500/600 dpi, Text mit Schriftstilen,
Bilder per Drag & Drop, Umwandlung in Schwarz/Weiß (Schwellwert, Halftone, Floyd-Steinberg,
Jarvis, Stucki), KI-Generierung über Higgsfield, Export als 1-bit PNG/TIFF.

Stand: **Etappe 1 + Higgsfield-Anbindung**. Offen: Projekte speichern/laden, Stilgrafiken-Bibliothek
(Etappe 2), Google/Claude-Generierung (Etappe 3), Illustrator-Export (Etappe 4).

## Einrichten (einmalig, Windows)

Voraussetzungen: **Node.js (LTS)** und **Python 3.10–3.13** (Haken „Add to PATH“).

```powershell
cd <Ordner dieses Projekts>
powershell -ExecutionPolicy Bypass -File .\setup.ps1
```

Das Skript legt `.venv` an, installiert alle Pakete und Electron und führt einen Selbsttest aus
(18 Tests, sollten alle bestehen).

## Starten

```powershell
npm start
```

oder Doppelklick auf `start.bat`. Die App startet ihr Python-Backend selbst (Port 8765).

## Higgsfield einrichten

1. In der **Higgsfield-Konsole** (console.higgsfield.ai) einen API-Key anlegen → Key-ID + Secret.
2. Guthaben aufladen. Die API ist **pay-as-you-go in USD** und getrennt von deinem Abo-Guthaben
   (Mindestaufladung laut Doku: 5 $). Dein Abo/Plan-Guthaben ist über die API nicht nutzbar.
3. In LaserForge: **⚙ Einstellungen** → Key-ID und Secret eintragen, Monatsbudget setzen.
   Die Keys landen im Windows-Tresor (Anmeldeinformationsverwaltung, Eintrag „LaserForge“),
   nicht in Dateien und nicht im Projektordner.
4. **✦ Generieren** → Prompt eingeben → Kosten schätzen → Generieren → Bild anklicken, um es
   einzufügen. Es läuft danach durch dieselbe S/W-Umwandlung wie jedes andere Bild.

**Alternative ohne API-Key (MCP):** ⚙ Einstellungen → Zugang „Higgsfield-Konto“ → „Bei Higgsfield
anmelden“ (OAuth im Browser, Token im Windows-Tresor). Verbrauch läuft über das Konto (Credits),
nicht in USD. Code: `backend/providers/higgsfield_mcp.py`. **Noch nie live getestet** (nur gegen einen
Mock-MCP-Server): Ob Higgsfield OAuth für eigene Apps zulässt und wie die Tool-Antworten genau
aussehen, zeigt erst der erste echte Versuch.

Das Credit-Feld unten zeigt den **lokal mitgezählten, geschätzten** Verbrauch gegen dein Budget.
Die Higgsfield-API bietet laut Dokumentation keine Abfrage des Restguthabens; den exakten Stand
siehst du in der Konsole.

## Testliste für den Hauptrechner

Diese Punkte konnte ich nicht selbst prüfen (kein Laser, keine Higgsfield-Zugangsdaten hier):

- [ ] **Higgsfield live:** Key eintragen, „Kosten schätzen“, dann 1 Bild generieren.
  Die Anbindung folgt der Doku (`Authorization: Key ID:SECRET`, Polling, `images[].url`) und ist
  gegen eine Mock-API getestet, aber noch nie gegen die echte API gelaufen.
  - Standardmodell ist `higgsfield-ai/soul/standard` (laut Doku ein Porträt-/Fashion-Modell).
    Für Linienkunst ist vielleicht ein anderes Modell besser: Pfad unter Einstellungen →
    „Modellpfad“ ändern. Andere Modelle erwarten evtl. andere Felder (aspect_ratio, resolution,
    num_images werden mitgeschickt) – bei Fehler 422 meldet die App die Ablehnung im Klartext.
  - Prüfen: Stimmt die Kostenschätzung? (Endpunkt `/estimate/<Modell>` ist nur für soul/v2
    dokumentiert.)
- [ ] **Dithering/Halftone an echter Gravur:** Testbild (Foto + Verlauf) mit 300/500/600 dpi in
  allen fünf Verfahren exportieren, am Laser vergleichen. Raster-Voreinstellungen (lpi, Winkel)
  sind Schätzwerte.
- [ ] **Detail 1:1** zeigt das Raster in Druckauflösung. Die Übersicht ist nur eine Näherung.
- [ ] Großes Format bei 600 dpi exportieren (z. B. 60 × 40 cm): Dauer und Speicherbedarf notieren
  (Limit im Code: 400 Mio. Pixel).
- [ ] Formate speichern („Weinbox“), App neu starten, Format laden.

## Bekannte Einschränkungen

- Schwarz gewinnt immer: weißer Text auf dunklem Bild ist nicht möglich.
- Schriften sind die Windows-Systemschriften; eigene `.ttf`/`.otf` in `data/fonts` erscheinen als
  Stil „Eigene“.
- Kein SVG-Import. Unterstützt: PNG, JPG, TIFF, WebP, BMP, GIF.
- Projekte werden noch nicht gespeichert (Etappe 2). Formate/Presets schon.

## Aufbau

```
app/            Electron-Hülle + Oberfläche (app/renderer: index.html, app.js, styles.css)
backend/        FastAPI: imaging.py (Dithering/Halftone), render.py (Pipeline), main.py (API),
                providers/higgsfield.py, secrets_store.py (Windows-Tresor)
tests/          pytest (Bildverarbeitung, Export, Higgsfield gegen Mock-API)
data/           (lokal, nicht im Umzug) Bilder, Presets, Nutzungszähler, eigene Schriften
```

Entwicklung ohne Electron: `npm run backend`, dann http://127.0.0.1:8765/ im Browser öffnen.
Tests: `npm test`.
