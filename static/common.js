// Delat mellan spelarvyn och TV-vyn: anslutning, rendering och små hjälpare.
'use strict';

const esc = (s) => String(s ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const dot = (p, cls = '') => `<span class="dot ${cls}" style="background:${esc(p.color)}">${esc((p.name || '?')[0].toUpperCase())}</span>`;
const tiles = (code) => `<div class="tiles" aria-label="Rumskod ${esc(code)}">${[...code].map((c) => `<span class="tile">${esc(c)}</span>`).join('')}</div>`;
const byId = (state, id) => state.players.find((p) => p.id === id) || { id, name: 'Någon', color: '#FFF4DC', score: 0 };
const lapsText = (n) => (n === 1 ? 'Ni kör ett varv.' : 'Ni kör två varv.');

function snow(count) {
  const el = document.getElementById('snow');
  let seed = 7;
  const rnd = () => { seed = (seed * 16807) % 2147483647; return seed / 2147483647; };
  let html = '';
  for (let i = 0; i < count; i++) {
    const depth = rnd();                        // 0 = långt bort, 1 = nära
    const size = 3 + depth * 6;
    const dur = 26 - depth * 18 + rnd() * 5;    // ungefär 8 till 31 sekunder
    html += `<span style="left:${(rnd() * 100).toFixed(1)}%;width:${size.toFixed(1)}px;height:${size.toFixed(1)}px;opacity:${(0.14 + depth * 0.26).toFixed(2)};animation-duration:${dur.toFixed(1)}s;animation-delay:-${(rnd() * dur).toFixed(1)}s"></span>`;
  }
  el.innerHTML = html + SLEIGH;
}

const SLEIGH = `<svg class="sleigh" viewBox="0 0 230 74" aria-hidden="true" fill="#FFF9EF" stroke="#FFF9EF" stroke-linecap="round" stroke-linejoin="round">
  <path d="M8 64 H74 Q88 64 88 50" fill="none" stroke-width="3.5"/>
  <path d="M24 64 V54 M62 64 V54" fill="none" stroke-width="3"/>
  <path d="M10 54 Q6 32 22 30 L26 42 H58 L66 26 Q80 30 76 54 Z" stroke-width="2"/>
  <circle cx="22" cy="25" r="11" stroke="none"/>
  <path d="M36 40 V26 Q36 18 44 18 Q52 18 52 26 V40 Z" stroke="none"/>
  <circle cx="44" cy="13" r="6.5" stroke="none"/>
  <path d="M38 10 Q44 -2 56 6 L50 11 Z" fill="#FFC94A" stroke="#FFC94A" stroke-width="1"/>
  <path d="M74 38 L150 36 M74 42 L150 40" fill="none" stroke-width="1.4"/>
  <ellipse cx="172" cy="40" rx="24" ry="9.5" stroke="none"/>
  <path d="M188 38 L200 18 L214 20 L211 27 L200 30 L196 44 Z" stroke-width="2"/>
  <path d="M202 18 L200 6 M201 12 L195 7 M201 11 L207 5 M208 19 L210 9 M209 14 L214 10" fill="none" stroke-width="2"/>
  <path d="M188 46 L200 62 M182 47 L178 66 M158 46 L146 60 M163 47 L168 66 M149 38 L143 34" fill="none" stroke-width="3.5"/>
  <circle cx="215" cy="22" r="3" fill="#FFC94A" stroke="none"/>
</svg>`;

// Ritar bara om när något faktiskt ändrats, och spelar in-animationer bara när skärmen byts.
function makeRenderer(root) {
  let lastHtml = null;
  let lastKey = null;
  return (key, html) => {
    const full = html.replace('__ENTER__', key !== lastKey ? 'enter' : '');
    const stable = html;
    if (stable === lastHtml) return;
    const keep = {};
    root.querySelectorAll('input[id]').forEach((i) => { keep[i.id] = i.value; });
    const focus = document.activeElement && document.activeElement.id;
    root.innerHTML = full;
    Object.entries(keep).forEach(([id, v]) => { const i = document.getElementById(id); if (i && v) i.value = v; });
    if (focus) { const f = document.getElementById(focus); if (f) f.focus(); }
    lastHtml = stable;
    lastKey = key;
  };
}

// WebSocket som återansluter av sig själv. hello() ger första meddelandet vid varje anslutning.
// En mobil som somnat kan ha en anslutning som ser öppen ut men är död. Därför pingas servern,
// och tystnar den, eller kommer sidan tillbaka efter att ha varit dold, kopplas det om direkt.
function makeSocket({ hello, onMessage, onStatus }) {
  let ws = null;
  let tries = 0;
  let timer = null;
  let wanted = false;
  let lastHeard = 0;
  let hiddenAt = 0;
  const url = `${location.protocol === 'https:' ? 'wss' : 'ws'}://${location.host}/ws`;
  function open() {
    clearTimeout(timer);
    if (ws && (ws.readyState === 0 || ws.readyState === 1)) return;
    const first = hello();
    if (!first) return;
    ws = new WebSocket(url);
    const mine = ws;
    lastHeard = Date.now();
    mine.onopen = () => { tries = 0; lastHeard = Date.now(); mine.send(JSON.stringify(first)); onStatus(true); };
    mine.onmessage = (e) => {
      if (ws !== mine) return;
      lastHeard = Date.now();
      let m; try { m = JSON.parse(e.data); } catch (_) { return; }
      if (m.t !== 'pong') onMessage(m);
    };
    mine.onclose = () => {
      if (ws !== mine) return;
      ws = null;
      onStatus(false);
      if (wanted) timer = setTimeout(open, Math.min(4000, 300 * 2 ** tries++));
    };
  }
  function redial() {
    if (!wanted) return;
    const old = ws;
    ws = null;
    if (old) { try { old.close(); } catch (_) { /* redan stängd */ } }
    tries = 0;
    open();
  }
  setInterval(() => {
    if (!wanted) return;
    if (ws && ws.readyState === 1) {
      if (Date.now() - lastHeard > 16000) redial();
      else ws.send('{"t":"ping"}');
    } else if (!ws) open();
  }, 6000);
  document.addEventListener('visibilitychange', () => {
    if (document.hidden) { hiddenAt = Date.now(); return; }
    if (!wanted) return;
    if (!ws || ws.readyState !== 1 || Date.now() - hiddenAt > 3000) redial();
  });
  window.addEventListener('pageshow', (e) => { if (e.persisted) redial(); });
  window.addEventListener('online', redial);
  return {
    start() { wanted = true; open(); },
    stop() { wanted = false; clearTimeout(timer); if (ws) { const w = ws; ws = null; try { w.close(); } catch (_) { /* redan stängd */ } } },
    send(msg) { if (ws && ws.readyState === 1) ws.send(JSON.stringify(msg)); else redial(); },
  };
}

const SUSPENSE = ['Den som inte hade en aning var', 'Nu spricker bluffen', 'Någon här har gissat sig fram', 'Vem nickade med utan att fatta?', 'En av er visste ingenting'];

const VOTES_MS = 2500;                 // rösterna räknas upp på namnen
const SUSPENSE_MS = VOTES_MS + 4800;   // måste stämma med SUSPENSE_SECONDS i game.py
const JURY_MS = 60000;

// Juryns tid som en krympande stapel. left = millisekunder kvar enligt servern, inklusive rouletten.
function timerBar(left) {
  const dur = Math.min(left, JURY_MS);
  const delay = Math.max(0, left - JURY_MS);
  return `<div class="tbar" aria-hidden="true"><span style="--from:${Math.round((dur / JURY_MS) * 100)}%;animation-duration:${dur}ms;animation-delay:${delay}ms"></span></div>`;
}

// Före avslöjandet: först räknas rösterna upp på alla namn samtidigt, sedan hoppar strålkastaren mellan
// spelarna, saktar in och stannar på den ovetande. Ligger utanför #app, så att en omritning (till
// exempel när någon återansluter) inte avbryter den.
let show = null; // { key, el, timers }

function closeSuspense() {
  if (!show || !show.el) return;
  show.timers.forEach(clearTimeout);
  show.el.remove();
  show.el = null;
  document.body.classList.remove('suspending');
}

// left = millisekunder kvar av momentet enligt servern, så att alla skärmar går i takt.
function runSuspense(state, left) {
  if (!state || state.phase !== 'guess') return closeSuspense();
  const key = `${state.code}:${state.round.n}`;
  if (show && show.key === key) return undefined;
  closeSuspense();
  show = { key, el: null, timers: [] };
  if (left < 500) return undefined;
  const done = Math.max(0, SUSPENSE_MS - left);
  const at = (ms, fn) => show.timers.push(setTimeout(fn, Math.max(0, ms - done)));

  const people = state.players.filter((p) => p.inRound);
  const votes = state.voteCounts || {};
  const badge = (p) => (votes[p.id] ? `<b class="count" data-n="${votes[p.id]}"></b>` : '');

  const box = document.createElement('div');
  box.className = 'suspense';
  box.setAttribute('aria-hidden', 'true');
  box.innerHTML = `<div class="kicker">Så här röstade ni</div>
    <div class="ring">${people.map((p) => `<span class="who" data-id="${esc(p.id)}">${dot(p)}<span class="nm">${esc(p.name)}</span>${badge(p)}</span>`).join('')}</div>
    <div class="dots"><span></span><span></span><span></span></div>`;
  document.body.appendChild(box);
  document.body.classList.add('suspending');
  show.el = box;

  const who = [...box.querySelectorAll('.who')];
  const spy = who.findIndex((w) => w.dataset.id === state.spyId);
  const light = (i) => { who.forEach((w) => w.classList.remove('hot')); if (who[i]) who[i].classList.add('hot'); };
  const top = Math.max(0, ...people.map((p) => votes[p.id] || 0));
  const tick = Math.min(500, 1500 / Math.max(1, top));
  for (let n = 1; n <= top; n++) {
    at(300 + (n - 1) * tick, () => box.querySelectorAll('.count').forEach((el) => {
      if (n > Number(el.dataset.n)) return; // den här har räknat klart
      el.textContent = n;
      el.classList.remove('up');
      void el.offsetWidth; // startar om poppen för varje steg
      el.classList.add('up');
    }));
  }
  at(VOTES_MS, () => {
    box.classList.add('spin');
    box.querySelector('.kicker').textContent = SUSPENSE[(state.round.n - 1) % SUSPENSE.length];
  });
  if (!matchMedia('(prefers-reduced-motion: reduce)').matches) {
    const steps = [];
    for (let t = 0, d = 70; t < 3000; t += d, d *= 1.09) steps.push(t);
    const n = who.length;
    const start = (((spy - (steps.length - 1)) % n) + n) % n;
    steps.forEach((ms, k) => at(VOTES_MS + ms, () => light((start + k) % n)));
  }
  at(VOTES_MS + 3300, () => { light(spy); box.classList.add('found'); });
  at(SUSPENSE_MS - 300, () => box.classList.add('gone'));
  at(SUSPENSE_MS, closeSuspense);
  return undefined;
}

const stampSize = (name, cap, perChar) => `font-size:min(${cap}, ${Math.round((perChar * 10) / Math.max(4, name.length)) / 10}vw)`;

function verdict(state, youId) {
  const r = state.result;
  const spy = byId(state, r.spyId);
  const me = r.spyId === youId;
  const who = me ? 'Du' : esc(spy.name);
  const good = r.outcome === 'approved';
  const stamp = good ? 'Rätt!' : r.outcome === 'rejected' ? 'Fel!' : 'Ingen dom';
  let detail;
  if (r.decidedBy) detail = `Juryn hann inte klart, så ${r.decidedBy === youId ? 'du' : esc(byId(state, r.decidedBy).name)} avgjorde: ${good ? 'rätt' : 'fel'}.`;
  else if (r.juryYes === r.juryNo) detail = `Lika i juryn, ${r.juryYes} mot ${r.juryNo}, och för rätt krävs majoritet.`;
  else if (r.outcome === 'rejected') detail = `${who} gissade fel. Juryn sa nej med ${r.juryNo} mot ${r.juryYes}.`;
  else detail = `${who} listade ut ordet. Juryn sa ja med ${r.juryYes} mot ${r.juryNo}.`;
  const word = `Ordet var <b class="word">${esc(r.word)}</b>`;
  const pointed = `${r.pointed === 0 ? 'Ingen' : `${r.pointed} av ${r.knowers}`} pekade ut ${me ? 'dig' : esc(spy.name)}${r.hid ? ', bonuspoäng för att smälta in.' : '.'}`;
  return { stamp, good, word, detail, pointed, spy, me };
}

function boardLines(state) {
  const gains = (state.result && state.result.gains) || {};
  return [...state.players].sort((x, y) => y.score - x.score).map((p) => `
    <div class="line">${dot(p)}<span class="name">${esc(p.name)}</span>
    <span class="gain ${gains[p.id] ? '' : 'none'}">+${gains[p.id] || 0}</span><span class="total">${p.score}</span></div>`).join('');
}
