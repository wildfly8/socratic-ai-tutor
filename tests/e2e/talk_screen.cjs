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
 * Three windows take part. The first has the microphone and the voice: states, barge-in by voice, by the button and by a
 * typed message, hold to talk by pointer and by key, Stop, a lost connection, the sizes of a desktop, a tablet and a phone. The
 * second, in another browser language and with reduced motion, takes the lesson over and fences the first. The third is
 * another learner's with a microphone that is refused: it types, shows the transcript, stops the tutor, and gets the
 * microphone back. No page has a character or a picture to look at; what is read is text.
 *
 * Nothing here records or sends a real voice: the only audio that can enter the browser is the generated file, and every
 * word typed is made up for the test.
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

// What is typed, all made up for the test.
const TYPED_BARGE = 'Wait, I think the second premise is false.';
const DRAFT = 'A thought that I have not sent yet.';
const T1 = 'I think the second premise is false.';
const T2 = 'It does not follow from the first premise.';
const T3_LINES = ['First line of my answer.', 'Second line of my answer.'];
const MANY = (i) => `Note ${i}: a longer remark about why the argument fails, written so that it wraps across several lines on a narrow screen.`;
const SESSION_THIRD = 'session-3';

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
  const log = { phases: [], activities: [], statuses: [], sources: [], gum: [], gumSettings: [], violations: [], levels: [], clipboard: 0 };
  window.__e2e = log;
  let lastPhase = null;
  let lastActivity = null;
  let lastStatus = null;
  const note = () => {
    const main = document.querySelector('main');
    if (main !== null) {
      const phase = main.getAttribute('data-phase');
      if (phase !== null && phase !== lastPhase) {
        lastPhase = phase;
        log.phases.push({ phase, at: Date.now() });
      }
      const activity = main.getAttribute('data-activity') ?? '';
      if (activity !== lastActivity) {
        lastActivity = activity;
        log.activities.push({ activity, at: Date.now() });
      }
    }
    const status = document.querySelector('[data-testid=status]')?.textContent ?? null;
    if (status !== lastStatus) {
      lastStatus = status;
      log.statuses.push({ text: status, at: Date.now() });
    }
  };
  new MutationObserver(note).observe(document, { subtree: true, childList: true, characterData: true, attributes: true, attributeFilter: ['data-phase', 'data-activity'] });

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

  // what the page asks the browser for as a microphone; a window may be told to have it refused
  const devices = navigator.mediaDevices;
  if (devices) {
    const original = devices.getUserMedia.bind(devices);
    devices.getUserMedia = async function (constraints) {
      log.gum.push(JSON.parse(JSON.stringify(constraints)));
      if (window.__denyMic) throw new DOMException('Permission denied', 'NotAllowedError');
      const stream = await original(constraints);
      log.gumSettings.push(stream.getAudioTracks().map((track) => track.getSettings()));
      return stream;
    };
  }

  // the page puts nothing on the clipboard and reads nothing from it
  const clipboard = navigator.clipboard;
  if (clipboard) {
    for (const name of ['writeText', 'readText', 'write', 'read']) {
      if (typeof clipboard[name] !== 'function') continue;
      const original = clipboard[name].bind(clipboard);
      clipboard[name] = (...rest) => {
        log.clipboard += 1;
        return original(...rest);
      };
    }
  }
  document.addEventListener('securitypolicyviolation', (event) => log.violations.push({ directive: event.violatedDirective, blocked: event.blockedURI }));

  // the microphone indicator's level, to know where the loop's bursts are
  setInterval(() => {
    const element = document.querySelector('[data-testid=mic-indicator]');
    if (!element) return;
    const ring = element.querySelector('[data-testid=mic-ring]');
    log.levels.push([Date.now(), Number((ring ?? element).style.getPropertyValue('--level') || 0)]);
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
        socket.sent.push({
          at: stamp(),
          kind: 'text',
          type: message.type ?? null,
          state: message.state ?? null,
          connection_id: message.type === 'hello' ? message.connection_id : null,
          has_token: message.type === 'hello' ? typeof message.session_token === 'string' && message.session_token.length > 0 : null,
          text: message.type === 'text' ? message.text : null, // made up for the test
          pasted: message.type === 'text' ? message.pasted : null,
          keys: Object.keys(message),
        });
      } else {
        socket.sent.push({ at: stamp(), kind: 'binary', bytes: payload.length });
      }
    });
    ws.on('framereceived', ({ payload }) => {
      if (typeof payload === 'string') {
        let message = {};
        try { message = JSON.parse(payload); } catch { /* not JSON */ }
        socket.received.push({
          at: stamp(),
          kind: 'text',
          type: message.type ?? null,
          state: message.state ?? null,
          reason: message.reason ?? null,
          speaker: message.speaker ?? null,
          caption_id: message.type === 'caption' ? message.id : null,
          caption_text: message.type === 'caption' ? message.text : null,
          modality: message.modality ?? null,
        });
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

const waitActivity = (page, activity, timeout = 10000) =>
  page.waitForFunction((wanted) => document.querySelector('main')?.getAttribute('data-activity') === wanted, activity, { timeout, polling: 20 });

const e2e = (page) => page.evaluate(() => ({ phases: window.__e2e.phases, activities: window.__e2e.activities, statuses: window.__e2e.statuses, sources: window.__e2e.sources, gum: window.__e2e.gum, gumSettings: window.__e2e.gumSettings, violations: window.__e2e.violations, clipboard: window.__e2e.clipboard }));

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

/**
 * Waits for the gateway's decision on the latest burst of the loop: the one moment in each 2.6 s at which the learner's utterance is
 * not open. The tutor does not fill a pause (VOX-D23): a line sent while an utterance is open waits for its decision and is dropped
 * if the utterance becomes a contribution, so the test sends its lines at the decision, about a second before the next burst.
 */
async function waitForDecision(timeout = 6000) {
  const count = (await api('/_e2e/state')).transcripts;
  await until(async () => (await api('/_e2e/state')).transcripts > count, 'the decision on a burst', timeout, 20);
}

async function centre(page, selector) {
  const box = await page.locator(selector).boundingBox();
  return { x: box.x + box.width / 2, y: box.y + box.height / 2, width: box.width, height: box.height };
}

/** A tap at the middle of an element, as a finger lands. */
async function tap(page, selector) {
  const target = await centre(page, selector);
  await page.mouse.click(target.x, target.y);
}

/** Where everything is, against the size of the window: nothing may be cut off, and nothing may make the page scroll. */
function measure(page) {
  return page.evaluate(() => {
    const rect = (selector) => {
      const element = document.querySelector(selector);
      if (!element) return null;
      const { top, left, right, bottom, width, height } = element.getBoundingClientRect();
      return { top, left, right, bottom, width, height };
    };
    const root = document.documentElement;
    const transcript = document.querySelector('[data-testid=transcript]');
    return {
      viewport: [window.innerWidth, window.innerHeight],
      scroll: [root.scrollWidth, root.scrollHeight],
      rects: {
        start: rect('[data-testid=start]'),
        talk: rect('[data-testid=talk]'),
        stop: rect('[data-testid=stop]'),
        retry: rect('[data-testid=retry]'),
        send: rect('[data-testid=send]'),
        typed: rect('[data-testid=typed-text]'),
        toggle: rect('[data-testid=transcript-toggle]'),
        transcript: rect('[data-testid=transcript]'),
        notice: rect('[data-testid=notice]'),
        mic: rect('[data-testid=mic-indicator]'),
      },
      targets: [...document.querySelectorAll('button, textarea')].map((element) => {
        const { width, height } = element.getBoundingClientRect();
        return { id: element.getAttribute('data-testid'), width, height };
      }),
      media: document.querySelectorAll('img, picture, canvas, video, audio, object, embed, figure').length,
      pictograms: [...document.querySelectorAll('svg')].map((svg) => svg.getAttribute('aria-hidden')),
      transcriptBox: transcript === null ? null : { scrollHeight: transcript.scrollHeight, clientHeight: transcript.clientHeight, scrollTop: transcript.scrollTop },
    };
  });
}

/** What the page shows to a reader: the lines of its text, and its tree as a screen reader names it. */
async function reading(page) {
  return {
    lines: (await page.evaluate(() => document.body.innerText)).split('\n').map((line) => line.trim()).filter((line) => line !== ''),
    tree: await page.locator('body').ariaSnapshot(),
  };
}

const CONTRAST_TARGETS = [
  ['heading', 'h1'],
  ['status', '[data-testid=status] span:last-child'],
  ['mic', '.mic-text'],
  ['start', '[data-testid=start]'],
  ['talk', '[data-testid=talk]'],
  ['stop', '[data-testid=stop]'],
  ['toggle', '[data-testid=transcript-toggle]'],
  ['talk help', '#talk-help'],
  ['typed label', '.typed label'],
  ['typed help', '#typed-help'],
  ['field', '[data-testid=typed-text]'],
  ['send', '[data-testid=send]'],
  ['retry', '[data-testid=retry]'],
  ['notice', '[data-testid=notice] p'],
  ['who', '.turn[data-speaker=tutor] .who'],
  ['who learner', '.turn[data-speaker=learner] .who'],
  ['how', '.turn .how'],
  ['said', '.turn .said'],
  ['empty', '[data-testid=transcript-empty]'],
];

/** The colors that the browser painted, text against what is behind it, for the pairs that carry words. */
function colors(page) {
  return page.evaluate((targets) => {
    const parse = (value) => {
      const numbers = value.slice(value.indexOf('(') + 1, value.indexOf(')')).split(/[,\s/]+/).filter(Boolean).map(Number);
      return { r: numbers[0], g: numbers[1], b: numbers[2], a: numbers[3] === undefined ? 1 : numbers[3] };
    };
    const behind = (element) => {
      for (let node = element; node !== null; node = node.parentElement) {
        const value = getComputedStyle(node).backgroundColor;
        if (parse(value).a > 0) return value;
      }
      return 'rgb(255, 255, 255)';
    };
    return targets.flatMap(([name, selector]) => {
      const element = document.querySelector(selector);
      if (element === null) return [];
      const style = getComputedStyle(element);
      return [{ name, color: style.color, background: behind(element), disabled: element.disabled === true, size: style.fontSize }];
    });
  }, CONTRAST_TARGETS);
}

async function colorsInBothSchemes(page) {
  const out = {};
  for (const scheme of ['light', 'dark']) {
    await page.emulateMedia({ colorScheme: scheme });
    await sleep(80);
    out[scheme] = await colors(page);
    out[`${scheme}Page`] = await page.evaluate(() => ({ background: getComputedStyle(document.body).backgroundColor, color: getComputedStyle(document.body).color, scheme: matchMedia('(prefers-color-scheme: dark)').matches ? 'dark' : 'light' }));
  }
  await page.emulateMedia({ colorScheme: 'light' });
  return out;
}

async function waitSynthesis(eventId, timeout = 12000) {
  return until(async () => {
    const entry = (await api('/_e2e/state')).synthesis[eventId];
    return entry && (entry.finished || entry.cancelled) ? entry : null;
  }, `the synthesis of ${eventId} to end`, timeout);
}

/** The lines of the transcript, as the page shows them. */
const transcriptLines = (page) =>
  page.evaluate(() =>
    [...document.querySelectorAll('[data-testid=transcript] li')].map((item) => ({
      speaker: item.getAttribute('data-speaker'),
      modality: item.getAttribute('data-modality'),
      who: item.querySelector('.who')?.textContent ?? null,
      how: item.querySelector('.how')?.textContent ?? null,
      said: item.querySelector('.said')?.textContent ?? null,
    })),
  );

const typedField = (page) => page.evaluate(() => { const field = document.querySelector('[data-testid=typed-text]'); return field === null ? null : { value: field.value, disabled: field.disabled }; });

/** Types a message as a person does (a made-up one) and sends it with Enter. */
async function typeAndSend(page, text) {
  await page.fill('[data-testid=typed-text]', text);
  await page.press('[data-testid=typed-text]', 'Enter');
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

  const context = await browser.newContext({ permissions: ['microphone'], viewport: { width: 1024, height: 768 }, locale: 'en-US', colorScheme: 'light' });
  await context.addInitScript(instrument);
  const page = await context.newPage();
  watch(page, 'first');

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
  }));
  report.idle = await reading(page);
  report.startRect = await centre(page, '[data-testid=start]');
  report.fit = { idle: await measure(page) };

  // --- S1 start -------------------------------------------------------------------------------------------------------
  mark('start');
  await tap(page, '[data-testid=start]');
  await waitPhase(page, 'listening');
  report.talkRect = await centre(page, '[data-testid=talk]');
  report.fit.listening = await measure(page);
  report.micOpenAfterStart = await page.getAttribute('[data-testid=mic-indicator]', 'data-open');
  report.live = await reading(page);
  report.colorsLive = await colorsInBothSchemes(page);

  // the keyboard reaches everything that can be pressed, in the order of the page, and shows where it is
  report.tabOrder = [];
  await page.click('h1'); // the keyboard goes on from where the pointer last was: the top of the page
  for (let i = 0; i < 4; i++) {
    await page.keyboard.press('Tab');
    report.tabOrder.push(await page.evaluate(() => {
      const element = document.activeElement;
      const style = getComputedStyle(element);
      return { id: element.getAttribute('data-testid'), outlineStyle: style.outlineStyle, outlineWidth: style.outlineWidth, text: element.textContent.trim().slice(0, 40) };
    }));
  }
  await page.evaluate(() => document.activeElement && document.activeElement.blur());

  // --- S2 a turn: the learner speaks, the tutor answers ---------------------------------------------------------------
  await api('/_e2e/reply', { on: true, text: 'Great job!' });
  mark('turn_one');
  await until(async () => (await e2e(page)).phases.some((p) => p.phase === 'speaking'), 'the tutor to answer', 12000);
  await until(async () => {
    const phases = (await e2e(page)).phases.map((p) => p.phase);
    return phases.lastIndexOf('listening') > phases.indexOf('speaking');
  }, 'the answer to end', 8000);
  await api('/_e2e/reply', { on: false });
  mark('turn_one_done');

  // the transcript is hidden until it is asked for, and then holds both sides
  report.transcriptHidden = await page.evaluate(() => ({ present: !!document.querySelector('[data-testid=transcript]'), expanded: document.querySelector('[data-testid=transcript-toggle]').getAttribute('aria-expanded') }));
  await page.click('[data-testid=transcript-toggle]');
  report.transcriptShown = await page.evaluate(() => {
    const log = document.querySelector('[data-testid=transcript]');
    return { expanded: document.querySelector('[data-testid=transcript-toggle]').getAttribute('aria-expanded'), role: log.getAttribute('role'), live: log.getAttribute('aria-live'), relevant: log.getAttribute('aria-relevant'), label: log.getAttribute('aria-label'), tabindex: log.getAttribute('tabindex') };
  });
  report.transcriptAfterTurn = await transcriptLines(page);
  report.fit.transcriptOpen = await measure(page);
  await page.click('[data-testid=transcript-toggle]');
  report.transcriptClosedAgain = await page.evaluate(() => ({ present: !!document.querySelector('[data-testid=transcript]'), expanded: document.querySelector('[data-testid=transcript-toggle]').getAttribute('aria-expanded') }));

  // --- S3 barge-in: the learner speaks over a long sentence, which the gateway paces like a real vendor ---------------------
  await waitForDecision();
  mark('barge_in_start');
  await api('/_e2e/speak', { text: 'x'.repeat(120), event_id: 'paced-long' });
  await waitPhase(page, 'speaking', 4000);
  report.motionNormal = await page.evaluate(() => getComputedStyle(document.querySelector('.dot')).animationName);
  await waitPhase(page, 'listening', 7000);
  mark('barge_in_end');
  report.synthesisPacedLong = await waitSynthesis('paced-long', 4000);

  // --- S4 the tail: a sentence that the gateway sends at once, which the page has to play out -------------------------------
  await sleep(1200); // the burst that interrupted is answered; let it settle
  await waitForDecision();
  mark('tail_start');
  await api('/_e2e/speak', { text: 'y'.repeat(80), event_id: 'fast-long' });
  await waitPhase(page, 'speaking', 4000);
  await waitPhase(page, 'listening', 7000);
  mark('tail_end');
  report.synthesisFastLong = await waitSynthesis('fast-long', 4000);

  // --- S5 hold to talk, by pointer and by key: pressed at the decision on a burst, nothing else is open, so the held utterance is the only one ---
  await sleep(1000);
  await waitForDecision();
  const talk = await centre(page, '[data-testid=talk]');
  const before = (await api('/_e2e/state')).transcripts;
  mark('talk_press');
  await page.mouse.move(talk.x, talk.y);
  await page.mouse.down();
  report.talkPressed = await page.getAttribute('[data-testid=talk]', 'aria-pressed');
  await sleep(700);
  await page.mouse.up();
  mark('talk_release');
  report.talkReleased = await page.getAttribute('[data-testid=talk]', 'aria-pressed');
  await sleep(300);
  report.buttonRecognized = (await api('/_e2e/state')).transcripts - before;

  await sleep(1000);
  await waitForDecision();
  await page.focus('[data-testid=talk]');
  const beforeKey = (await api('/_e2e/state')).transcripts;
  mark('key_press');
  await page.keyboard.down('Space');
  await sleep(120);
  report.keyPressed = await page.getAttribute('[data-testid=talk]', 'aria-pressed');
  await sleep(600);
  await page.keyboard.up('Space');
  mark('key_release');
  report.keyReleased = await page.getAttribute('[data-testid=talk]', 'aria-pressed');
  await sleep(300);
  report.keyRecognized = (await api('/_e2e/state')).transcripts - beforeKey;
  await page.evaluate(() => document.activeElement && document.activeElement.blur());

  // --- S6 barge-in by the button: immediate and explicit ------------------------------------------------------------------------
  await sleep(1200);
  await waitForDecision();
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

  // --- S7 barge-in by a typed message: the page stops the tutor at once, and the message reaches the gateway whole ---------------
  await sleep(1500);
  await waitForDecision();
  await api('/_e2e/speak', { text: 'w'.repeat(120), event_id: 'paced-typed' });
  await waitPhase(page, 'speaking', 4000);
  await sleep(250);
  mark('typed_barge_in');
  await typeAndSend(page, TYPED_BARGE);
  mark('typed_sent');
  report.typedFieldAfter = await typedField(page);
  report.synthesisPacedTyped = await waitSynthesis('paced-typed', 4000);
  await until(async () => (await e2e(page)).phases.some((p) => p.phase === 'thinking' && p.at >= report.markers.find((m) => m.name === 'typed_barge_in').at), 'the gateway to take the message', 4000);

  // --- S8 Stop: the tutor stops at once, the gateway hears one control, and the closing line comes --------------------------------
  await sleep(1500);
  await waitForDecision();
  await api('/_e2e/speak', { text: 's'.repeat(120), event_id: 'paced-stop' });
  await waitPhase(page, 'speaking', 4000);
  await sleep(250);
  mark('stop_press');
  await page.click('[data-testid=stop]');
  report.stopImmediate = await page.evaluate(() => ({ status: document.querySelector('[data-testid=status]')?.textContent ?? null, disabled: document.querySelector('[data-testid=stop]').disabled }));
  report.synthesisPacedStop = await waitSynthesis('paced-stop', 4000);
  await until(() => page.evaluate(() => { const button = document.querySelector('[data-testid=stop]'); return button !== null && !button.disabled; }), 'Stop to be offered again after the closing line', 12000);
  mark('stop_done');

  // --- S9 the network goes: an unsent draft is kept, and the page reconnects with a new connection ------------------------------
  await sleep(500);
  await page.fill('[data-testid=typed-text]', DRAFT);
  mark('drop');
  await api('/_e2e/drop', {});
  await waitPhase(page, 'offline', 4000);
  report.offline = await page.evaluate(() => ({
    notice: document.querySelector('[data-testid=notice]')?.textContent ?? null,
    mic: document.querySelector('[data-testid=mic-indicator]').getAttribute('data-open'),
    buttons: [...document.querySelectorAll('button')].map((button) => button.textContent.trim()),
    typed: { value: document.querySelector('[data-testid=typed-text]').value, disabled: document.querySelector('[data-testid=typed-text]').disabled },
    send: document.querySelector('[data-testid=send]').disabled,
  }));
  await until(async () => (await e2e(page)).phases.slice(-1)[0].phase === 'listening', 'the page to come back', 8000);
  mark('reconnected');
  report.afterReconnect = await typedField(page);
  await page.fill('[data-testid=typed-text]', '');

  // --- S10 a tablet held upright, and a phone ----------------------------------------------------------------------------------
  await page.setViewportSize({ width: 768, height: 1024 });
  await sleep(200);
  report.fit.portrait = await measure(page);
  await page.setViewportSize({ width: 320, height: 640 });
  await sleep(200);
  report.fit.phone = await measure(page);
  await page.setViewportSize({ width: 1024, height: 768 });
  await sleep(200);

  // --- S11 a second window takes the lesson over; the first is fenced and stays closed -----------------------------------------------
  const countBefore = (await api('/_e2e/state')).connections_opened;
  const quietContext = await browser.newContext({ permissions: ['microphone'], viewport: { width: 1024, height: 768 }, reducedMotion: 'reduce', locale: 'fr-FR', colorScheme: 'light' });
  await quietContext.addInitScript(instrument);
  const second = await quietContext.newPage();
  watch(second, 'second');
  mark('second_window');
  await second.goto(`${args.base}/#token=${args.token2}`);
  await tap(second, '[data-testid=start]');
  await waitPhase(second, 'listening', 8000);
  report.secondScreen = await second.evaluate(() => ({
    lang: document.documentElement.lang,
    status: document.querySelector('[data-testid=status]')?.textContent ?? null,
    talk: document.querySelector('[data-testid=talk]')?.textContent.trim() ?? null,
    languages: navigator.languages,
  }));
  await waitPhase(page, 'fenced', 6000);
  mark('fenced');
  report.fit.fenced = await measure(page);
  report.fenced = await page.evaluate(() => ({
    notice: document.querySelector('[data-testid=notice]')?.textContent ?? null,
    mic: document.querySelector('[data-testid=mic-indicator]').getAttribute('data-open'),
    buttons: [...document.querySelectorAll('button')].map((button) => button.textContent.trim()),
    typedForm: !!document.querySelector('[data-testid=typed-form]'),
    phase: document.querySelector('main').getAttribute('data-phase'),
  }));
  await sleep(2500); // a fenced window stays closed: nothing reconnects in all this time
  report.afterFence = { connectionsOpened: (await api('/_e2e/state')).connections_opened - countBefore, firstPhase: await page.getAttribute('main', 'data-phase'), secondPhase: await second.getAttribute('main', 'data-phase') };

  // the second window runs with reduced motion: its state dot must not move
  await api('/_e2e/speak', { text: 'q'.repeat(20), event_id: 'paced-second' });
  await waitPhase(second, 'speaking', 4000);
  report.motionReduced = await second.evaluate(() => ({
    dot: getComputedStyle(document.querySelector('.dot')).animationName,
    query: matchMedia('(prefers-reduced-motion: reduce)').matches,
    status: document.querySelector('[data-testid=status]')?.textContent ?? null,
  }));

  // --- S12 the page goes to the background: the lesson stops, the microphone closes, a tap brings it back ---------------------------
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
    typedForm: !!document.querySelector('[data-testid=typed-form]'),
  }));
  mark('background_idle');

  // --- S13 another learner, whose microphone is refused: the lesson goes on by typing --------------------------------------------------
  const typingContext = await browser.newContext({ permissions: ['microphone'], viewport: { width: 360, height: 720 }, locale: 'de-DE', colorScheme: 'light' });
  await typingContext.addInitScript(() => { window.__denyMic = true; });
  await typingContext.addInitScript(instrument);
  const third = await typingContext.newPage();
  watch(third, 'third');
  mark('third_window');
  await third.goto(`${args.base}/#token=${args.token3}`);
  await waitPhase(third, 'idle');
  await tap(third, '[data-testid=start]');
  await waitPhase(third, 'blocked', 8000);
  await waitActivity(third, 'listening', 4000);
  report.blocked = await third.evaluate(() => ({
    notice: document.querySelector('[data-testid=notice]')?.textContent ?? null,
    mic: document.querySelector('[data-testid=mic-indicator]').getAttribute('data-open'),
    buttons: [...document.querySelectorAll('button')].map((button) => button.textContent.trim()),
    talk: !!document.querySelector('[data-testid=talk]'),
    typed: { disabled: document.querySelector('[data-testid=typed-text]').disabled },
    status: document.querySelector('[data-testid=status]')?.textContent ?? null,
  }));
  report.blockedReading = await reading(third);
  report.fit.blocked = await measure(third);
  report.colorsBlocked = await colorsInBothSchemes(third);

  await api('/_e2e/reply', { on: true, text: 'Why do you think so?' });
  const spokenOnce = async (eventPrefix) => {
    await waitActivity(third, 'speaking', 6000);
    await waitActivity(third, 'listening', 6000);
    return eventPrefix;
  };
  mark('third_typed_1');
  await typeAndSend(third, T1);
  report.thirdFieldAfterFirst = await typedField(third);
  await spokenOnce('reply');

  // a message that has something pasted in is said to be: the page tells a paste by the event, whatever is then edited
  mark('third_typed_2');
  await third.focus('[data-testid=typed-text]');
  await third.evaluate(() => { document.querySelector('[data-testid=typed-text]').dispatchEvent(new ClipboardEvent('paste', { bubbles: true, cancelable: true })); });
  await third.keyboard.insertText(T2);
  await third.click('[data-testid=send]');
  await spokenOnce('reply');

  // Shift and Enter start a new line, and Enter sends the whole of it
  mark('third_typed_3');
  await third.fill('[data-testid=typed-text]', T3_LINES[0]);
  await third.press('[data-testid=typed-text]', 'Shift+Enter');
  report.afterShiftEnter = await typedField(third);
  await third.keyboard.type(T3_LINES[1]);
  await third.press('[data-testid=typed-text]', 'Enter');
  await spokenOnce('reply');

  // white space cannot be sent: the button is off, Enter does nothing, and what was typed stays
  await sleep(300);
  const framesBeforeBlank = (await api('/_e2e/state')).deliveries;
  await third.fill('[data-testid=typed-text]', '   ');
  report.blank = { sendDisabled: await third.evaluate(() => document.querySelector('[data-testid=send]').disabled) };
  await third.press('[data-testid=typed-text]', 'Enter');
  await sleep(300);
  report.blank.after = await typedField(third);
  report.blank.delivered = (await api('/_e2e/state')).deliveries - framesBeforeBlank;
  await third.fill('[data-testid=typed-text]', '');

  // Stop, with no microphone: the tutor stops at once and the closing line is the tutoring service's
  await api('/_e2e/reply', { on: false });
  await api('/_e2e/speak', { session_id: SESSION_THIRD, text: 'p'.repeat(120), event_id: 'paced-blocked-stop' });
  await waitActivity(third, 'speaking', 4000);
  await sleep(250);
  mark('blocked_stop');
  await third.click('[data-testid=stop]');
  report.blockedStopImmediate = await third.evaluate(() => ({ status: document.querySelector('[data-testid=status]')?.textContent ?? null, disabled: document.querySelector('[data-testid=stop]').disabled }));
  report.synthesisBlockedStop = await waitSynthesis('paced-blocked-stop', 4000);
  await until(() => third.evaluate(() => { const button = document.querySelector('[data-testid=stop]'); return button !== null && !button.disabled; }), 'Stop to be offered again', 12000);
  await waitActivity(third, 'listening', 6000);
  mark('blocked_stop_done');

  // the transcript: both sides in order, the typed ones marked, the line breaks kept
  await third.click('[data-testid=transcript-toggle]');
  report.transcriptBlocked = await transcriptLines(third);
  report.colorsTranscript = await colorsInBothSchemes(third);

  // a long conversation: the transcript scrolls inside the page, which does not, and it follows the newest line
  for (let i = 1; i <= 14; i++) {
    await typeAndSend(third, MANY(i));
    await sleep(120);
  }
  await sleep(500);
  report.fit.longTranscript = await measure(third);
  report.longTranscript = await transcriptLines(third);
  await third.setViewportSize({ width: 320, height: 568 });
  await sleep(200);
  report.fit.blockedNarrow = await measure(third);
  await third.setViewportSize({ width: 360, height: 720 });
  await sleep(200);

  // the microphone comes back: a draft is still there, the voice controls appear, the connection was never lost
  const connectionsBeforeRetry = (await api('/_e2e/state')).connections_opened;
  await third.fill('[data-testid=typed-text]', DRAFT);
  await third.evaluate(() => { window.__denyMic = false; });
  mark('retry_mic');
  await third.click('[data-testid=retry]');
  await third.waitForFunction(() => ['listening', 'thinking', 'speaking'].includes(document.querySelector('main')?.getAttribute('data-phase') ?? ''), undefined, { timeout: 8000, polling: 20 });
  mark('mic_back');
  report.recovered = await third.evaluate(() => ({
    phase: document.querySelector('main').getAttribute('data-phase'),
    mic: document.querySelector('[data-testid=mic-indicator]').getAttribute('data-open'),
    talk: !!document.querySelector('[data-testid=talk]'),
    retry: !!document.querySelector('[data-testid=retry]'),
    typed: { value: document.querySelector('[data-testid=typed-text]').value, disabled: document.querySelector('[data-testid=typed-text]').disabled },
  }));
  report.recovered.connectionsOpened = (await api('/_e2e/state')).connections_opened - connectionsBeforeRetry;
  report.colorsRecovered = await colorsInBothSchemes(third);

  // --- the end: what each page kept and logged ----------------------------------------------------------------------------------------
  for (const [name, target] of [['first', page], ['second', second], ['third', third]]) {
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
