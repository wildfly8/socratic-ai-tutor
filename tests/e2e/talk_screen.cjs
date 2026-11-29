'use strict';
/*
 * The browser half of the end-to-end test of the talk screen (tests/e2e/test_talk_screen.py runs it and judges what it reports).
 *
 * Headless Chromium with a fake microphone that plays a synthetic loop (a burst of speech-like sound every 2.6 s, see
 * synthetic_audio.py) drives the page served by the real gateway, while this script plays the parts of the tutor and the
 * network through the server's test routes. It makes no judgement: it observes (the page's phases with their times, what the
 * browser sent and received on its WebSocket, which Web Audio sources were scheduled and stopped, what was requested, what
 * was stored, what was logged) and writes it as JSON to the file named by `out`. Progress goes to stderr.
 *
 * Nothing here records or sends a real voice: the only audio that can enter the browser is the generated file.
 */

const fs = require('node:fs');
const { chromium } = require('playwright');

const args = JSON.parse(process.argv[2]);
const report = { markers: [], pages: {}, chromiumArgs: [], steps: [], failure: null };
const stamp = () => Date.now();
const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));
const progress = (text) => process.stderr.write(`[e2e ${((Date.now() - started) / 1000).toFixed(1)}s] ${text}\n`);
const started = Date.now();
const mark = (name, extra = {}) => {
  report.markers.push({ name, at: stamp(), ...extra });
  progress(name);
};

async function api(path, body) {
  const response = await fetch(args.base + path, {
    method: body === undefined ? 'GET' : 'POST',
    headers: { 'content-type': 'application/json' },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  return response.json();
}

async function until(predicate, what, timeoutMs = 10000, everyMs = 25) {
  const deadline = Date.now() + timeoutMs;
  for (;;) {
    const value = await predicate();
    if (value) return value;
    if (Date.now() > deadline) throw new Error(`timed out waiting for ${what}`);
    await sleep(everyMs);
  }
}

/** The instrument that runs in every page before the page's own scripts: it observes, it changes nothing. */
function instrument() {
  const log = { phases: [], sources: [], gum: [], gumSettings: [], violations: [], levels: [] };
  window.__e2e = log;
  let last = null;
  const note = () => {
    const phase = document.querySelector('main')?.getAttribute('data-phase') ?? null;
    if (phase !== null && phase !== last) {
      last = phase;
      log.phases.push({ phase, at: Date.now() });
    }
  };
  new MutationObserver(note).observe(document, { subtree: true, childList: true, attributes: true, attributeFilter: ['data-phase'] });

  // what Web Audio is asked to play, and told to stop
  const Source = window.AudioBufferSourceNode;
  const start = Source.prototype.start;
  const stop = Source.prototype.stop;
  Source.prototype.start = function (when) {
    log.sources.push({ kind: 'start', when, duration: this.buffer ? this.buffer.duration : 0, now: this.context.currentTime, at: Date.now() });
    return start.apply(this, arguments);
  };
  Source.prototype.stop = function () {
    log.sources.push({ kind: 'stop', now: this.context.currentTime, at: Date.now() });
    return stop.apply(this, arguments);
  };

  // what the page asks the browser for as a microphone
  const devices = navigator.mediaDevices;
  if (devices) {
    const original = devices.getUserMedia.bind(devices);
    devices.getUserMedia = async function (constraints) {
      log.gum.push(JSON.parse(JSON.stringify(constraints)));
      const stream = await original(constraints);
      log.gumSettings.push(stream.getAudioTracks().map((track) => track.getSettings()));
      return stream;
    };
  }
  document.addEventListener('securitypolicyviolation', (event) => log.violations.push({ directive: event.violatedDirective, blocked: event.blockedURI }));

  // the microphone indicator's level, to know where the loop's bursts are
  setInterval(() => {
    const element = document.querySelector('[data-testid=mic-indicator]');
    if (!element) return;
    log.levels.push([Date.now(), Number(element.style.getPropertyValue('--level') || 0)]);
    if (log.levels.length > 400) log.levels.splice(0, 100);
  }, 40);
}

function watch(page, name) {
  const entry = { name, ws: [], requests: [], console: [], errors: [] };
  report.pages[name] = entry;
  page.on('websocket', (ws) => {
    const socket = { url: ws.url(), sent: [], received: [], closedAt: null, openedAt: stamp() };
    entry.ws.push(socket);
    ws.on('framesent', ({ payload }) => {
      if (typeof payload === 'string') {
        let message = {};
        try { message = JSON.parse(payload); } catch { /* not JSON */ }
        socket.sent.push({ at: stamp(), kind: 'text', type: message.type ?? null, state: message.state ?? null, connection_id: message.type === 'hello' ? message.connection_id : null, has_token: message.type === 'hello' ? typeof message.session_token === 'string' && message.session_token.length > 0 : null, keys: Object.keys(message) });
      } else {
        socket.sent.push({ at: stamp(), kind: 'binary', bytes: payload.length });
      }
    });
    ws.on('framereceived', ({ payload }) => {
      if (typeof payload === 'string') {
        let message = {};
        try { message = JSON.parse(payload); } catch { /* not JSON */ }
        socket.received.push({ at: stamp(), kind: 'text', type: message.type ?? null, state: message.state ?? null, reason: message.reason ?? null, picture_asset_id: message.picture_asset_id ?? null });
      } else {
        socket.received.push({ at: stamp(), kind: 'binary', bytes: payload.length });
      }
    });
    ws.on('close', () => { socket.closedAt = stamp(); });
  });
  page.on('request', (request) => entry.requests.push({ url: request.url(), method: request.method(), type: request.resourceType() }));
  page.on('console', (message) => entry.console.push({ type: message.type(), text: message.text().slice(0, 200), url: message.location().url }));
  page.on('pageerror', (error) => entry.errors.push(String(error.message).slice(0, 200)));
}

const waitPhase = (page, phase, timeout = 10000) =>
  page.waitForFunction((wanted) => document.querySelector('main')?.getAttribute('data-phase') === wanted, phase, { timeout, polling: 20 });

const e2e = (page) => page.evaluate(() => ({ phases: window.__e2e.phases, sources: window.__e2e.sources, gum: window.__e2e.gum, gumSettings: window.__e2e.gumSettings, violations: window.__e2e.violations }));

/** Waits until a burst of the fake microphone has just ended: the next one is about 1.8 s away. */
function waitQuietAfterBurst(page, timeout = 8000) {
  return page.waitForFunction(
    () => {
      const levels = window.__e2e.levels;
      const now = Date.now();
      const recent = levels.filter(([at]) => at > now - 260);
      const loud = levels.some(([at, level]) => at > now - 1500 && at <= now - 260 && level >= 0.2);
      return loud && recent.length >= 4 && recent.every(([, level]) => level < 0.05);
    },
    undefined,
    { timeout, polling: 20 },
  );
}

async function centre(page, selector) {
  const box = await page.locator(selector).boundingBox();
  return { x: box.x + box.width / 2, y: box.y + box.height / 2, width: box.width, height: box.height };
}

/** A tap at the middle of an element, as a finger lands: the start button pulses, and a locator click would wait for it to hold still. */
async function tap(page, selector) {
  const target = await centre(page, selector);
  await page.mouse.click(target.x, target.y);
}

/** Where everything is, against the size of the window: a lesson never scrolls, and a button that is cut off cannot be pressed. */
function measure(page) {
  return page.evaluate(() => {
    const rect = (selector) => {
      const element = document.querySelector(selector);
      if (!element) return null;
      const { top, left, right, bottom, width, height } = element.getBoundingClientRect();
      return { top, left, right, bottom, width, height };
    };
    const root = document.documentElement;
    return {
      viewport: [window.innerWidth, window.innerHeight],
      scroll: [root.scrollWidth, root.scrollHeight],
      rects: { character: rect('.character'), start: rect('[data-testid=start]'), talk: rect('[data-testid=talk]'), retry: rect('[data-testid=retry]'), picture: rect('[data-testid=picture-card]'), notice: rect('[data-testid=notice]'), mic: rect('[data-testid=mic-indicator]') },
    };
  });
}

async function waitSynthesis(eventId, timeout = 12000) {
  return until(async () => {
    const entry = (await api('/_e2e/state')).synthesis[eventId];
    return entry && (entry.finished || entry.cancelled) ? entry : null;
  }, `the synthesis of ${eventId} to end`, timeout);
}

let browser = null;

async function main() {
  const flags = [
    '--no-sandbox',
    '--use-fake-ui-for-media-stream',
    '--use-fake-device-for-media-stream',
    `--use-file-for-fake-audio-capture=${args.wav}`,
  ];
  report.chromiumArgs = flags;
  try {
    browser = await chromium.launch({ args: flags });
  } catch (error) {
    report.failure = { stage: 'launch', message: String(error.message).slice(0, 300) };
    return;
  }

  const context = await browser.newContext({ permissions: ['microphone'], viewport: { width: 1024, height: 768 }, locale: 'ko-KR' });
  await context.addInitScript(instrument);
  const page = await context.newPage();
  watch(page, 'tablet');

  // --- S0 the page ----------------------------------------------------------------------------------------------------
  mark('load');
  await page.goto(`${args.base}/#token=${args.token}`);
  await waitPhase(page, 'idle');
  report.load = await page.evaluate(() => ({
    hash: location.hash,
    href: location.href,
    title: document.title,
    lang: document.documentElement.lang,
    reduced: matchMedia('(prefers-reduced-motion: reduce)').matches,
    text: document.body.innerText,
  }));
  report.startRect = await centre(page, '[data-testid=start]');
  report.fit = { idle: await measure(page) };

  // --- S1 start -------------------------------------------------------------------------------------------------------
  mark('start');
  await tap(page, '[data-testid=start]');
  await waitPhase(page, 'listening');
  report.talkRectLandscape = await centre(page, '[data-testid=talk]');
  report.fit.listening = await measure(page);
  report.micOpenAfterStart = await page.getAttribute('[data-testid=mic-indicator]', 'data-open');

  // --- S2 a turn: the child speaks, the tutor answers ---------------------------------------------------------------------
  await api('/_e2e/reply', { on: true, text: 'Great job!' });
  mark('turn_one');
  await until(async () => (await e2e(page)).phases.some((p) => p.phase === 'speaking'), 'the tutor to answer', 12000);
  await until(async () => {
    const phases = (await e2e(page)).phases.map((p) => p.phase);
    return phases.lastIndexOf('listening') > phases.indexOf('speaking');
  }, 'the answer to end', 8000);
  await api('/_e2e/reply', { on: false });
  mark('turn_one_done');

  // --- S3 barge-in: the child speaks over a long sentence, which the gateway paces like a real vendor ---------------------------
  await waitQuietAfterBurst(page);
  mark('barge_in_start');
  await api('/_e2e/speak', { text: 'x'.repeat(120), event_id: 'paced-long' });
  await waitPhase(page, 'speaking', 4000);
  report.motionNormal = await page.evaluate(() => getComputedStyle(document.querySelector('.character .mouth-open')).animationName);
  await waitPhase(page, 'listening', 7000);
  mark('barge_in_end');
  report.synthesisPacedLong = await waitSynthesis('paced-long', 4000);

  // --- S4 the tail: a sentence that the gateway sends at once, which the tablet has to play out ---------------------------------
  await sleep(1200); // the burst that interrupted is answered; let it settle
  await waitQuietAfterBurst(page);
  mark('tail_start');
  await api('/_e2e/speak', { text: 'y'.repeat(80), event_id: 'fast-long' });
  await waitPhase(page, 'speaking', 4000);
  await waitPhase(page, 'listening', 7000);
  mark('tail_end');
  report.synthesisFastLong = await waitSynthesis('fast-long', 4000);

  // --- S5 tap to talk ---------------------------------------------------------------------------------------------------------
  await sleep(1500);
  const before = (await api('/_e2e/state')).transcripts;
  const talk = await centre(page, '[data-testid=talk]');
  mark('talk_press');
  await page.mouse.move(talk.x, talk.y);
  await page.mouse.down();
  report.talkPressed = await page.getAttribute('[data-testid=talk]', 'aria-pressed');
  await sleep(700);
  await page.mouse.up();
  mark('talk_release');
  report.talkReleased = await page.getAttribute('[data-testid=talk]', 'aria-pressed');
  await until(async () => (await api('/_e2e/state')).transcripts > before, 'the button\'s utterance to be recognized', 4000);

  // --- S6 barge-in by the button: immediate and explicit -----------------------------------------------------------------------
  await sleep(1200);
  await api('/_e2e/speak', { text: 'z'.repeat(120), event_id: 'paced-button' });
  await waitPhase(page, 'speaking', 4000);
  await sleep(250);
  mark('button_barge_in');
  await page.mouse.move(talk.x, talk.y);
  await page.mouse.down();
  await waitPhase(page, 'listening', 2000);
  mark('button_barge_in_listening');
  await sleep(300);
  await page.mouse.up();
  report.synthesisPacedButton = await waitSynthesis('paced-button', 4000);

  // --- S7 the picture card ------------------------------------------------------------------------------------------------------
  await sleep(800);
  mark('picture');
  await api('/_e2e/display', { picture_asset_id: 'apple-1' });
  await page.waitForSelector('[data-testid=picture-card] img', { timeout: 4000 });
  report.picture = await page.evaluate(() => {
    const image = document.querySelector('[data-testid=picture-card] img');
    const card = document.querySelector('[data-testid=picture-card]');
    return { src: image.getAttribute('src'), complete: image.complete, width: image.naturalWidth, alt: image.getAttribute('alt'), text: card.textContent, label: card.getAttribute('aria-label') };
  }).catch(() => null);
  await until(() => page.evaluate(() => { const i = document.querySelector('[data-testid=picture-card] img'); return i && i.complete && i.naturalWidth > 0; }), 'the picture to load', 4000);
  report.pictureLoaded = await page.evaluate(() => { const i = document.querySelector('[data-testid=picture-card] img'); return { complete: i.complete, width: i.naturalWidth, height: i.naturalHeight }; });
  await api('/_e2e/display', { picture_asset_id: null });
  await page.waitForSelector('[data-testid=picture-card]', { state: 'detached', timeout: 4000 });
  mark('picture_cleared');
  await api('/_e2e/display', { picture_asset_id: 'missing-1' });
  await page.waitForSelector('[data-testid=picture-empty]', { timeout: 4000 });
  report.pictureMissing = await page.evaluate(() => ({ empty: !!document.querySelector('[data-testid=picture-empty]'), images: document.querySelectorAll('[data-testid=picture-card] img').length }));
  await api('/_e2e/display', { picture_asset_id: null });
  mark('picture_missing_done');

  // --- S8 the network goes: the tablet reconnects with a new connection ----------------------------------------------------------
  mark('drop');
  await api('/_e2e/drop', {});
  await waitPhase(page, 'offline', 4000);
  report.offline = await page.evaluate(() => ({ notice: document.querySelector('[data-testid=notice]')?.textContent ?? null, mic: document.querySelector('[data-testid=mic-indicator]').getAttribute('data-open'), buttons: document.querySelectorAll('button').length }));
  await until(async () => (await e2e(page)).phases.slice(-1)[0].phase === 'listening', 'the tablet to come back', 8000);
  mark('reconnected');

  // --- S9 a portrait tablet ---------------------------------------------------------------------------------------------------------
  await page.setViewportSize({ width: 768, height: 1024 });
  await sleep(200);
  report.talkRectPortrait = await centre(page, '[data-testid=talk]');
  report.fit.portrait = await measure(page);
  await api('/_e2e/display', { picture_asset_id: 'apple-1' });
  await page.waitForSelector('[data-testid=picture-card]', { timeout: 4000 });
  await sleep(200);
  report.fit.portraitPicture = await measure(page);
  await page.setViewportSize({ width: 1024, height: 768 });
  await sleep(200);
  report.fit.landscapePicture = await measure(page);
  await api('/_e2e/display', { picture_asset_id: null });
  await page.waitForSelector('[data-testid=picture-card]', { state: 'detached', timeout: 4000 });

  // --- S10 a second tablet takes the lesson over; the first is fenced and stays closed -------------------------------------------------
  const countBefore = (await api('/_e2e/state')).connections_opened;
  const quietContext = await browser.newContext({ permissions: ['microphone'], viewport: { width: 1024, height: 768 }, reducedMotion: 'reduce', locale: 'en-US' });
  await quietContext.addInitScript(instrument);
  const second = await quietContext.newPage();
  watch(second, 'second');
  mark('second_tablet');
  await second.goto(`${args.base}/#token=${args.token2}`);
  await tap(second, '[data-testid=start]');
  await waitPhase(second, 'listening', 8000);
  report.secondScreen = await second.evaluate(() => ({ lang: document.documentElement.lang, status: document.querySelector('[data-testid=status]')?.textContent ?? null, talk: document.querySelector('[data-testid=talk]')?.getAttribute('aria-label') ?? null }));
  await waitPhase(page, 'fenced', 6000);
  mark('fenced');
  report.fit.fenced = await measure(page);
  report.fenced = await page.evaluate(() => ({
    notice: document.querySelector('[data-testid=notice]')?.textContent ?? null,
    mic: document.querySelector('[data-testid=mic-indicator]').getAttribute('data-open'),
    buttons: document.querySelectorAll('button').length,
    phase: document.querySelector('main').getAttribute('data-phase'),
  }));
  await sleep(2500); // a fenced tablet stays closed: nothing reconnects in all this time
  report.afterFence = { connectionsOpened: (await api('/_e2e/state')).connections_opened - countBefore, firstPhase: await page.getAttribute('main', 'data-phase'), secondPhase: await second.getAttribute('main', 'data-phase') };

  // the second tablet runs with reduced motion: its character must not animate
  await api('/_e2e/speak', { text: 'q'.repeat(20), event_id: 'paced-second' });
  await waitPhase(second, 'speaking', 4000);
  report.motionReduced = await second.evaluate(() => ({
    mouth: getComputedStyle(document.querySelector('.character .mouth-open')).animationName,
    body: getComputedStyle(document.querySelector('.character .sway')).animationName,
    query: matchMedia('(prefers-reduced-motion: reduce)').matches,
    mouthShown: getComputedStyle(document.querySelector('.character .mouth-open')).display,
  }));

  // --- S11 the page goes to the background: the lesson stops, the microphone closes, the child taps to come back ------------------------------------
  mark('background');
  await second.evaluate(() => {
    Object.defineProperty(document, 'hidden', { configurable: true, get: () => true });
    document.dispatchEvent(new Event('visibilitychange'));
  });
  await waitPhase(second, 'idle', 3000);
  report.background = await second.evaluate(() => ({
    phase: document.querySelector('main').getAttribute('data-phase'),
    mic: document.querySelector('[data-testid=mic-indicator]').getAttribute('data-open'),
    start: !!document.querySelector('[data-testid=start]'),
    talk: !!document.querySelector('[data-testid=talk]'),
  }));
  mark('background_idle');

  // --- the end: what each page kept and logged ----------------------------------------------------------------------------------------
  for (const [name, target] of [['tablet', page], ['second', second]]) {
    const entry = report.pages[name];
    Object.assign(entry, await e2e(target));
    entry.storage = await target.evaluate(async () => ({
      local: localStorage.length,
      session: sessionStorage.length,
      cookie: document.cookie,
      databases: (await indexedDB.databases()).length,
      caches: (await caches.keys()).length,
    }));
    entry.finalPhase = await target.getAttribute('main', 'data-phase');
  }
  report.server = await api('/_e2e/state');
  mark('done');
}

main()
  .catch((error) => {
    report.failure = report.failure ?? { stage: 'scenario', message: String(error && error.message).slice(0, 400) };
  })
  .finally(async () => {
    if (browser !== null) await browser.close().catch(() => undefined);
    fs.writeFileSync(args.out, JSON.stringify(report)); // a file, not stdout: a pipe cuts a long write short when the process exits
    process.exit(0);
  });
