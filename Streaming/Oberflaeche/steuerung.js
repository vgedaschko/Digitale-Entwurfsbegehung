// Steuerungsleiste der Entwurfsbegehung.
// Alle Browser sehen denselben Stream. Nur der steuernde Browser sendet Maus und Tastatur;
// Unreal prueft das zusaetzlich anhand der Steuerungsmarke (siehe Steuerungsfilter.cpp).
(() => {
  'use strict';
  const params = new URLSearchParams(location.search);
  const moderatorCode = params.get('moderator') || '';
  let name = params.get('name') || localStorage.getItem('begehung.name') || '';

  let ich = null;          // { id, geheim }
  let zustand = null;
  let steuere = false;
  let gesendeteEpoche = 0;
  let bestaetigteEpoche = 0;
  let markeTimer = null;
  const gehalten = new Map(); // code -> keyCode

  // ------------------------------------------------------------ Oberflaeche
  const leiste = document.createElement('div');
  leiste.id = 'begehung-leiste';
  leiste.setAttribute('role', 'toolbar');
  leiste.innerHTML = `
    <span id="begehung-status" aria-live="polite">Verbinde …</span>
    <button id="begehung-anfordern" type="button" hidden>Steuerung anfordern</button>
    <button id="begehung-zurueckziehen" type="button" hidden>Anfrage zurückziehen</button>
    <button id="begehung-uebernehmen" type="button" hidden>Steuerung übernehmen</button>
    <span id="begehung-anfragen"></span>
    <button id="begehung-name" type="button" title="Anzeigenamen ändern"></button>
    <span id="begehung-teilnehmer"></span>`;
  const hinweis = document.createElement('div');
  hinweis.id = 'begehung-hinweis';
  hinweis.hidden = true;

  function einhaengen() {
    const ziel = document.fullscreenElement && document.fullscreenElement.tagName !== 'VIDEO'
      ? document.fullscreenElement : document.body;
    ziel.appendChild(leiste);
    ziel.appendChild(hinweis);
    const quelle = document.getElementById('geodatenhinweis');
    if (quelle) ziel.appendChild(quelle);
  }
  document.addEventListener('fullscreenchange', einhaengen);

  const $ = (id) => document.getElementById(id);

  function zeigeHinweis(text) {
    hinweis.textContent = text;
    hinweis.hidden = false;
    clearTimeout(zeigeHinweis.t);
    zeigeHinweis.t = setTimeout(() => { hinweis.hidden = true; }, 4000);
  }

  // ------------------------------------------------------------ Server
  async function aktion(art, extra = {}) {
    if (!ich) return;
    try {
      const r = await fetch('/begehung/aktion', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ id: ich.id, geheim: ich.geheim, aktion: art, ...extra })
      });
      if (!r.ok) {
        const f = await r.json().catch(() => ({}));
        zeigeHinweis(f.fehler ? `Nicht möglich: ${f.fehler}` : 'Aktion fehlgeschlagen');
      }
    } catch { zeigeHinweis('Server nicht erreichbar'); }
  }

  function verbinden() {
    const q = new URLSearchParams();
    if (name) q.set('name', name);
    if (moderatorCode) q.set('moderator', moderatorCode);
    const quelle = new EventSource('/begehung/ereignisse?' + q.toString());
    quelle.onmessage = (e) => {
      const m = JSON.parse(e.data);
      if (m.typ === 'willkommen') ich = { id: m.id, geheim: m.geheim };
      else if (m.typ === 'zustand') anwenden(m);
    };
    quelle.onerror = () => {
      $('begehung-status').textContent = 'Verbindung zum Begehungsserver unterbrochen …';
      if (steuere) steuerungAbgeben();
    };
  }

  // ------------------------------------------------------------ Pixel Streaming
  function ps() { return window.pixelStreaming; }

  function eingabenErlauben(an) {
    const s = ps();
    if (!s) return;
    for (const flag of ['KeyboardInput', 'MouseInput', 'TouchInput', 'GamepadInput']) {
      try { s.config.setFlagEnabled(flag, an); } catch { /* Flag in dieser Version nicht vorhanden */ }
    }
  }

  function tastenLoslassen() {
    for (const [code, keyCode] of gehalten) {
      document.dispatchEvent(new KeyboardEvent('keyup', {
        bubbles: true, code, keyCode,
        location: code.endsWith('Right') ? 2 : code.endsWith('Left') ? 1 : 0
      }));
    }
    gehalten.clear();
  }

  function steuerungAbgeben() {
    // erst Tasten loslassen (solange die Eingabe noch aktiv ist), dann sperren
    tastenLoslassen();
    if (document.pointerLockElement) document.exitPointerLock();
    eingabenErlauben(false);
    steuere = false;
  }

  function markeSenden() {
    const m = zustand && zustand.marke;
    const s = ps();
    if (!m || !s || bestaetigteEpoche >= m.epoche) return;
    try {
      s.emitUIInteraction(m);
      gesendeteEpoche = m.epoche;
    } catch { /* Datenkanal noch nicht offen, naechster Versuch */ }
  }

  function antwortHoeren() {
    const s = ps();
    if (!s || antwortHoeren.fertig) return;
    antwortHoeren.fertig = true;
    s.addResponseEventListener('begehung-steuerung', (text) => {
      let m;
      try { m = JSON.parse(text); } catch { return; }
      if (m.typ !== 'steuerungsantwort') return;
      if (m.ergebnis === 'angenommen') {
        bestaetigteEpoche = Math.max(bestaetigteEpoche, m.epoche);
        if (zustand && zustand.steuernd === zustand.du) {
          eingabenErlauben(true);
          steuere = true;
        }
        darstellen();
      } else if (m.grund === 'signatur') {
        zeigeHinweis('Unreal hat die Steuerungsmarke abgelehnt (Schlüssel passt nicht).');
      }
    });
    // Neue Verbindung zu Unreal (z. B. nach Neustart): Marke erneut vorlegen
    s.addEventListener('dataChannelOpen', () => { bestaetigteEpoche = 0; markeSenden(); });
  }

  // ------------------------------------------------------------ Zustand
  function anwenden(m) {
    zustand = m;
    const binIch = m.steuernd === m.du;
    if (!binIch && steuere) {
      steuerungAbgeben();
      zeigeHinweis(`Die Steuerung liegt jetzt bei ${m.steuerName}.`);
    }
    if (!binIch) eingabenErlauben(false);
    if (binIch && !steuere && bestaetigteEpoche < (m.marke?.epoche ?? 0)) {
      zeigeHinweis('Du hast die Steuerung. Ins Bild klicken, dann W/A/S/D und Maus.');
    }
    markeSenden();
    darstellen();
  }

  function darstellen() {
    const m = zustand;
    if (!m) return;
    const binIch = m.steuernd === m.du;
    const mich = m.teilnehmer.find(t => t.id === m.du);
    const wartet = !!mich?.anfrage;
    let status;
    if (binIch) status = steuere ? 'Du steuerst' : 'Du steuerst gleich …';
    else if (m.steuernd) status = `${m.steuerName} steuert`;
    else status = 'Niemand steuert';
    $('begehung-status').textContent = status;
    leiste.classList.toggle('steuert', binIch);
    $('begehung-anfordern').hidden = binIch || wartet || m.moderator;
    $('begehung-zurueckziehen').hidden = binIch || !wartet;
    $('begehung-uebernehmen').hidden = binIch || !m.moderator;
    $('begehung-name').textContent = mich ? mich.name : '';

    const anfragen = $('begehung-anfragen');
    anfragen.replaceChildren();
    if (binIch || m.moderator) {
      for (const t of m.teilnehmer.filter(t => t.anfrage)) {
        const box = document.createElement('span');
        box.className = 'anfrage';
        box.append(`${t.name} möchte steuern `);
        const ja = document.createElement('button');
        ja.type = 'button';
        ja.textContent = 'Abgeben';
        ja.onclick = () => aktion('abgeben', { ziel: t.id });
        const nein = document.createElement('button');
        nein.type = 'button';
        nein.textContent = 'Ablehnen';
        nein.onclick = () => aktion('ablehnen', { ziel: t.id });
        box.append(ja, nein);
        anfragen.append(box);
      }
    }
    $('begehung-teilnehmer').textContent = `${m.teilnehmer.length} im Raum`;
    $('begehung-teilnehmer').title = m.teilnehmer.map(t => t.name + (t.id === m.steuernd ? ' (steuert)' : '')).join('\n');
  }

  leiste.addEventListener('click', (e) => {
    const id = e.target && e.target.id;
    if (id === 'begehung-anfordern') aktion('anfordern');
    else if (id === 'begehung-zurueckziehen') aktion('zurueckziehen');
    else if (id === 'begehung-uebernehmen') aktion('uebernehmen');
    else if (id === 'begehung-name') {
      const neu = prompt('Anzeigename', name || $('begehung-name').textContent);
      if (neu && neu.trim()) {
        name = neu.trim().slice(0, 32);
        localStorage.setItem('begehung.name', name);
        aktion('umbenennen', { name });
      }
    }
  });
  // Klicks in der Leiste nicht an das Video weiterreichen
  for (const typ of ['mousedown', 'mouseup', 'click', 'pointerdown']) {
    leiste.addEventListener(typ, (e) => e.stopPropagation());
  }

  // Tasten merken, die der Steuernde haelt, um sie beim Wechsel loszulassen
  document.addEventListener('keydown', (e) => { if (steuere) gehalten.set(e.code, e.keyCode); }, true);
  document.addEventListener('keyup', (e) => gehalten.delete(e.code), true);
  window.addEventListener('blur', () => { if (steuere) tastenLoslassen(); });
  document.addEventListener('visibilitychange', () => { if (document.hidden && steuere) tastenLoslassen(); });

  // ------------------------------------------------------------ Start
  function start() {
    einhaengen();
    const warten = setInterval(() => {
      if (!ps()) return;
      clearInterval(warten);
      eingabenErlauben(false); // bis Unreal die Marke bestaetigt
      antwortHoeren();
      verbinden();
      markeTimer = setInterval(markeSenden, 1000);
    }, 100);
  }
  if (document.readyState === 'complete') start(); else window.addEventListener('load', start);
})();
