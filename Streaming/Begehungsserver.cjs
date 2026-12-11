// Begehungsserver: Epics Signalling-Server (Pixel Streaming Infrastructure UE5.8-0.1.0)
// plus Steuerungsuebergabe. Alle Browser sehen denselben Stream, genau einer steuert.
//
// Aufruf: node Begehungsserver.cjs <Pfad zur gebauten Infrastruktur>
// Umgebung: BEGEHUNG_SCHLUESSEL (hex, gemeinsam mit Unreal), BEGEHUNG_MODERATOR (Code),
//           BEGEHUNG_BIND (127.0.0.1 oder 0.0.0.0), BEGEHUNG_LOG (Pfad zum Unreal-Log)
'use strict';
const fs = require('node:fs');
const path = require('node:path');
const http = require('node:http');
const crypto = require('node:crypto');
const { createRequire } = require('node:module');

const release = process.argv[2];
if (!release) throw Error('Pfad zur gebauten PixelStreamingInfrastructure UE5.8-0.1.0 angeben.');
const root = path.resolve(release);
const fromRelease = createRequire(path.join(root, 'package.json'));
const express = fromRelease('express');
const { SignallingServer, InitLogging } = fromRelease('@epicgames-ps/lib-pixelstreamingsignalling-ue5.8');

const settings = require('./Sitzung.json');
const schluessel = Buffer.from(process.env.BEGEHUNG_SCHLUESSEL || '', 'hex');
if (schluessel.length < 16) throw Error('BEGEHUNG_SCHLUESSEL fehlt (mindestens 16 Byte hex).');
const moderatorCode = process.env.BEGEHUNG_MODERATOR || '';
const bindAddress = process.env.BEGEHUNG_BIND || '127.0.0.1';
const engineLog = process.env.BEGEHUNG_LOG || '';
const streamerId = settings.streamer_id || 'Entwurfsbegehung';

const www = path.join(root, 'SignallingWebServer', 'www');
if (!fs.existsSync(path.join(www, 'player.html'))) throw Error('Das gebaute Epic-Frontend fehlt.');
InitLogging({ logDir: path.join(process.cwd(), 'Sitzungsprotokolle') });

// ---------------------------------------------------------------- Player-Seite
const credit = `<aside id="geodatenhinweis" aria-label="Quelle der Standortdaten">
  <a href="https://www.lgln.niedersachsen.de/" target="_blank" rel="noopener noreferrer">© GeoBasis-DE/LGLN ${new Date().getFullYear()}</a>
  · <a href="https://creativecommons.org/licenses/by/4.0/" target="_blank" rel="noopener noreferrer">CC BY 4.0</a> · Daten geändert
</aside>`;
const player = fs.readFileSync(path.join(www, 'player.html'), 'utf8')
  // keine Google-Schriften (DSGVO)
  .replace(/<link\b[^>]*https:\/\/fonts\.(?:googleapis|gstatic)\.com[^>]*>/gi, '')
  .replace('</head>', '<link rel="stylesheet" href="/begehung/steuerung.css"></head>')
  .replace('</body>', credit + '<script src="/begehung/steuerung.js"></script></body>');

let warmSince = null;
function ready() {
  if (!session.streamerRegistry.find(streamerId)) return false;
  if (warmSince === null) {
    // Unreal schreibt die Diagnosewerte erst, wenn die Karte geladen und die Shader fertig sind.
    if (engineLog) {
      if (!fs.existsSync(engineLog)) return false;
      const output = fs.readFileSync(engineLog, 'utf8');
      if (!/\]r\.ScreenPercentage = "100"\s+LastSetBy:/.test(output)) return false;
    }
    warmSince = Date.now();
  }
  return Date.now() - warmSince >= 3500;
}

const app = express();
app.disable('x-powered-by');
app.get(['/', '/player.html'], (req, res) => {
  if (ready()) return res.type('html').send(player);
  const timer = setInterval(() => {
    if (ready()) { clearInterval(timer); res.type('html').send(player); }
  }, 500);
  res.on('close', () => clearInterval(timer));
});
app.get('/begehung/steuerung.js', (req, res) => res.sendFile(path.join(__dirname, 'Oberflaeche', 'steuerung.js')));
app.get('/begehung/steuerung.css', (req, res) => res.sendFile(path.join(__dirname, 'Oberflaeche', 'steuerung.css')));
app.get('/sitzung/bereit', (req, res) => res.json({ bereit: ready() }));
app.use(express.static(www));

// ---------------------------------------------------------------- Steuerung
// Teilnehmer: oeffentliche id (fuer alle sichtbar), geheim (nur der eigene Browser)
const teilnehmer = new Map(); // id -> { id, geheim, name, moderator, seit, anfrageSeit, res }
let steuernd = null;          // id
let epoche = 0;
let marke = null;             // { epoche, sitzung, mac }

function neueMarke(id) {
  epoche = Math.max(epoche + 1, Date.now());
  const sitzung = crypto.randomBytes(8).toString('hex');
  const mac = crypto.createHmac('sha1', schluessel).update(`steuerung:${epoche}:${sitzung}`, 'utf8').digest('hex');
  marke = { typ: 'steuerungsmarke', epoche, sitzung, mac };
  steuernd = id;
  for (const t of teilnehmer.values()) if (t.id === id) t.anfrageSeit = null;
  protokoll(`Steuerung an ${name(id)} (Epoche ${epoche})`);
}

function name(id) { return teilnehmer.get(id)?.name ?? 'niemand'; }
function protokoll(text) { console.log(new Date().toISOString().slice(11, 19), text); }

function naechsterSteuernder() {
  const liste = [...teilnehmer.values()];
  const anfragend = liste.filter(t => t.anfrageSeit).sort((a, b) => a.anfrageSeit - b.anfrageSeit);
  const kandidat = anfragend[0] ?? liste.sort((a, b) => a.seit - b.seit)[0];
  if (kandidat) neueMarke(kandidat.id); else { steuernd = null; marke = null; }
}

function zustandFuer(t) {
  return {
    typ: 'zustand',
    du: t.id,
    moderator: t.moderator,
    steuernd,
    steuerName: steuernd ? name(steuernd) : null,
    epoche,
    teilnehmer: [...teilnehmer.values()]
      .sort((a, b) => a.seit - b.seit)
      .map(x => ({ id: x.id, name: x.name, anfrage: !!x.anfrageSeit, moderator: x.moderator })),
    marke: t.id === steuernd ? marke : null
  };
}

function senden(t, objekt) {
  t.res.write(`data: ${JSON.stringify(objekt)}\n\n`);
}

function verteilen() {
  for (const t of teilnehmer.values()) senden(t, zustandFuer(t));
}

function bereinigterName(roh, fallback) {
  const s = String(roh || '').replace(/[\u0000-\u001f<>]/g, '').trim().slice(0, 32);
  return s || fallback;
}

let gastNummer = 0;
app.get('/begehung/ereignisse', (req, res) => {
  res.set({
    'Content-Type': 'text/event-stream; charset=utf-8',
    'Cache-Control': 'no-cache, no-transform',
    'Connection': 'keep-alive',
    'X-Accel-Buffering': 'no'
  });
  res.flushHeaders();
  const t = {
    id: crypto.randomUUID(),
    geheim: crypto.randomBytes(24).toString('hex'),
    name: bereinigterName(req.query.name, `Gast ${++gastNummer}`),
    moderator: moderatorCode !== '' && req.query.moderator === moderatorCode,
    seit: Date.now(),
    anfrageSeit: null,
    res
  };
  teilnehmer.set(t.id, t);
  protokoll(`${t.name} verbunden${t.moderator ? ' (Moderation)' : ''}, ${teilnehmer.size} im Raum`);
  senden(t, { typ: 'willkommen', id: t.id, geheim: t.geheim });
  if (!steuernd) neueMarke(t.id);
  verteilen();

  const puls = setInterval(() => res.write(': puls\n\n'), 15000);
  res.on('close', () => {
    clearInterval(puls);
    teilnehmer.delete(t.id);
    protokoll(`${t.name} getrennt, ${teilnehmer.size} im Raum`);
    if (steuernd === t.id) naechsterSteuernder();
    verteilen();
  });
});

app.post('/begehung/aktion', express.json({ limit: '4kb' }), (req, res) => {
  const { id, geheim, aktion, ziel, name: neuerName } = req.body || {};
  const t = teilnehmer.get(id);
  if (!t || typeof geheim !== 'string' || geheim.length !== t.geheim.length
      || !crypto.timingSafeEqual(Buffer.from(geheim), Buffer.from(t.geheim))) {
    return res.status(403).json({ fehler: 'unbekannte Sitzung' });
  }
  const istSteuernd = steuernd === t.id;
  switch (aktion) {
    case 'anfordern':
      if (!istSteuernd && !t.anfrageSeit) { t.anfrageSeit = Date.now(); protokoll(`${t.name} fordert Steuerung an`); }
      break;
    case 'zurueckziehen':
      t.anfrageSeit = null;
      break;
    case 'abgeben': {
      // an ein bestimmtes Ziel oder an die aelteste Anfrage
      if (!istSteuernd && !t.moderator) return res.status(403).json({ fehler: 'nicht steuernd' });
      const zielT = ziel ? teilnehmer.get(ziel) : [...teilnehmer.values()]
        .filter(x => x.anfrageSeit).sort((a, b) => a.anfrageSeit - b.anfrageSeit)[0];
      if (!zielT) return res.status(409).json({ fehler: 'niemand wartet' });
      neueMarke(zielT.id);
      break;
    }
    case 'ablehnen': {
      if (!istSteuernd && !t.moderator) return res.status(403).json({ fehler: 'nicht steuernd' });
      const zielT = teilnehmer.get(ziel);
      if (zielT) zielT.anfrageSeit = null;
      break;
    }
    case 'uebernehmen':
      if (!t.moderator) return res.status(403).json({ fehler: 'nur Moderation' });
      if (!istSteuernd) neueMarke(t.id);
      break;
    case 'umbenennen':
      t.name = bereinigterName(neuerName, t.name);
      break;
    default:
      return res.status(400).json({ fehler: 'unbekannte Aktion' });
  }
  verteilen();
  res.json({ ok: true });
});

// ---------------------------------------------------------------- Server
const httpServer = http.createServer(app);
const session = new SignallingServer({
  httpServer,
  streamerPort: settings.streamer_port,
  streamerWsOptions: { host: '127.0.0.1' },
  maxSubscribers: settings.max_players,
  peerOptions: { iceServers: [] },
  playerKeepaliveTimeout: 30000
});
httpServer.listen(settings.player_port, bindAddress, () =>
  console.log(`Begehungsserver: http://${bindAddress === '0.0.0.0' ? 'localhost' : bindAddress}:${settings.player_port} (max. ${settings.max_players} Browser)`));
