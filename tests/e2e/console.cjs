'use strict';
/*
 * The browser half of the end-to-end test of the teacher console (tests/e2e/test_console.py runs it and judges what it reports).
 *
 * Headless Chromium, on a laptop and on a tablet, in Korean and in English, drives the page that the real console API serves over a scripted
 * class of synthetic children: it opens the class, watches the floor and Lumi's state follow what happens in the room, gives each command
 * (by mouse and by keyboard), opens a breakout, receives a hand-back, a safety hold and a lost breakout, loses Lumi, loses the stream, is sent
 * a message it cannot read, ends the class, and makes the requests that a forger would. It makes no judgement: it observes (what each screen
 * said, what was disabled, how big each control was, what the browser sent, saw and kept) and writes it as JSON to the file named by `out`.
 *
 * Nothing here is a real child or a real teacher: the children are the server's synthetic ones.
 */

const fs = require('node:fs');
const path = require('node:path');
const { chromium } = require('playwright');

const args = JSON.parse(process.argv[2]);
const report = { failure: null, flows: {}, cookies: [], requests: [], console: [], pageErrors: [], violations: [], shots: [] };
const started = Date.now();
const progress = (text) => process.stderr.write(`[console ${((Date.now() - started) / 1000).toFixed(1)}s] ${text}\n`);

async function api(route, body) {
  const response = await fetch(args.base + route, {
    method: body === undefined ? 'GET' : 'POST',
    headers: { 'content-type': 'application/json' },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  return response.json();
}
const inject = (body) => api('/_e2e/inject', { class: 'class-1', ...body });

function instrument() {
  window.__e2e = { violations: [] };
  document.addEventListener('securitypolicyviolation', (event) => window.__e2e.violations.push({ directive: event.violatedDirective, blocked: event.blockedURI }));
}

function watch(page, name) {
  page.on('request', (request) => report.requests.push({ page: name, method: request.method(), url: request.url(), type: request.resourceType() }));
  page.on('console', (message) => report.console.push({ page: name, type: message.type(), text: message.text().slice(0, 200) }));
  page.on('pageerror', (error) => report.pageErrors.push({ page: name, message: String(error.message).slice(0, 200) }));
}

const T = (id) => `[data-testid="${id}"]`;
const text = async (page, selector) => ((await page.textContent(selector)) ?? '').trim();
const body = (page) => page.evaluate(() => document.body.innerText);
const until = (page, selector, state = 'visible') => page.waitForSelector(selector, { state });
const untilText = (page, selector, wanted) =>
  page.waitForFunction(([sel, want]) => (document.querySelector(sel)?.textContent ?? '').includes(want), [selector, wanted]);
const disabled = (page, id) => page.getAttribute(T(id), 'aria-disabled').then((v) => v === 'true');

/** Where everything is, against the size of the screen: no sideways scroll, every control big enough to touch, every field labelled. */
function measure(page) {
  return page.evaluate(() => {
    const root = document.documentElement;
    const shown = (element) => {
      const box = element.getBoundingClientRect();
      const style = getComputedStyle(element);
      return box.width > 0 && box.height > 0 && style.visibility !== 'hidden' && style.display !== 'none' && !element.closest('.skip') && !element.closest('.sr-only');
    };
    const controls = [...document.querySelectorAll('button, a[href], select, summary, input, label.option')].filter(shown);
    const boxes = controls.map((element) => {
      const { width, height } = element.getBoundingClientRect();
      const target = element.matches('input[type=checkbox]') ? element.closest('label') : element;
      const real = target.getBoundingClientRect();
      return { tag: element.tagName.toLowerCase(), label: (element.textContent || element.getAttribute('aria-label') || '').trim().slice(0, 24), width: Math.round(Math.max(width, real.width)), height: Math.round(Math.max(height, real.height)) };
    });
    return {
      viewport: [window.innerWidth, window.innerHeight],
      scrollWidth: root.scrollWidth,
      controls: boxes.length,
      small: boxes.filter((box) => box.height < 44),
      h1: document.querySelectorAll('h1').length,
      main: document.querySelectorAll('main').length,
      unlabelled: [...document.querySelectorAll('input, select')].filter((element) => !element.labels || element.labels.length === 0).map((element) => element.name || element.type),
      outside: [...document.querySelectorAll('body *')].filter(shown).filter((e) => e.getBoundingClientRect().right > window.innerWidth + 1 && !e.closest('.table-wrap')).length,
    };
  });
}

async function shot(page, name) {
  if (!args.shots) return;
  fs.mkdirSync(args.shots, { recursive: true });
  const file = path.join(args.shots, `${name}.png`);
  await page.screenshot({ path: file });
  report.shots.push(file);
}

/** What the screen says about each room, child and alert: read from the page, not from the server. */
const roomsOf = (page) =>
  page.evaluate(() =>
    [...document.querySelectorAll('[data-testid^="room-"]')].map((room) => ({
      id: room.getAttribute('data-testid').slice(5),
      mode: room.getAttribute('data-mode'),
      floor: room.querySelector('[data-testid^="floor-"]')?.textContent ?? '',
      holder: room.querySelector('[data-testid^="floor-"]')?.getAttribute('data-holder') ?? '',
      lumi: room.querySelector('[data-testid^="lumi-"]')?.getAttribute('data-lumi') ?? '',
      members: [...room.querySelectorAll('[data-testid^="members-"] li')].map((li) => li.textContent),
      drift: room.querySelector('[data-testid^="drift-"]')?.textContent ?? '',
      ladder: room.querySelector('[data-testid^="ladder-"]')?.textContent ?? null,
      modeText: room.querySelector('[data-testid^="mode-"]')?.textContent ?? '',
    })),
  );

const childrenOf = (page) =>
  page.evaluate(() =>
    [...document.querySelectorAll('[data-testid^="child-"]')].map((row) => ({
      id: row.getAttribute('data-testid').slice(6),
      name: row.querySelector('th')?.textContent ?? '',
      status: row.getAttribute('data-status'),
      here: row.querySelector('[data-testid=here]')?.textContent ?? '',
      eligible: row.querySelector('[data-testid=eligible]')?.textContent ?? '',
      room: row.querySelectorAll('td')[0]?.textContent ?? '',
    })),
  );

const alertsOf = (page) =>
  page.evaluate(() =>
    [...document.querySelectorAll('[data-testid=alerts] li.alert')].map((card) => {
      const style = getComputedStyle(card);
      return {
        id: card.getAttribute('data-alert-id'),
        severity: card.getAttribute('data-severity'),
        text: card.textContent,
        borderWidth: parseFloat(style.borderTopWidth),
        titleSize: parseFloat(getComputedStyle(card.querySelector('.alert-title')).fontSize),
      };
    }),
  );

async function press(page, id) {
  await page.click(T(id));
}

async function flow(browser, { lang, locale, viewport, name }) {
  progress(`${name}: begin`);
  await api('/_e2e/reset', {});
  const context = await browser.newContext({ viewport, locale, deviceScaleFactor: 2, hasTouch: viewport.width < 1000 });
  await context.addInitScript(instrument);
  context.setDefaultTimeout(10000);
  const page = await context.newPage();
  watch(page, name);
  const rec = { lang, viewport: [viewport.width, viewport.height], fit: {}, seen: {} };
  report.flows[name] = rec;
  const before = await api('/_e2e/state');

  // --- no session: the console says so and asks for nothing ---------------------------------------------------------------------
  const bare = await browser.newContext({ viewport, locale });
  const barePage = await bare.newPage();
  const bareResponse = await barePage.goto(`${args.base}/console.html`);
  await barePage.waitForSelector(T('signed-out'));
  rec.noSession = { status: bareResponse.status(), text: await text(barePage, T('signed-out')), me: await barePage.evaluate(() => fetch('/api/me').then((r) => r.status)), view: await barePage.evaluate(() => fetch('/api/classes/class-1/view').then((r) => r.status)) };
  await bare.close();

  // --- sign in (the development operator) and choose a class --------------------------------------------------------------------
  const response = await page.goto(`${args.base}/`);
  rec.document = { status: response.status(), headers: response.headers(), url: page.url() };
  await page.waitForSelector(T('chooser'));
  rec.chooser = { lang: await page.getAttribute('html', 'lang'), title: await page.title(), h1: await text(page, 'h1'), classes: await page.$$eval('[data-testid^="class-class"]', (n) => n.map((x) => x.textContent)), focus: await page.evaluate(() => document.activeElement?.tagName ?? null), banner: await text(page, T('draft-banner')) };
  rec.fit.chooser = await measure(page);
  if (lang === 'en') await page.click(T('lang-en'));
  else await page.click(T('lang-ko'));
  await page.click(T('class-class-1'));
  await until(page, T('class-screen'));
  await until(page, T('status-strip'));
  await page.waitForFunction(() => document.querySelectorAll('[data-testid^="child-"]').length === 5);
  rec.screen = {
    lang: await page.getAttribute('html', 'lang'),
    title: await page.title(),
    hash: await page.evaluate(() => location.hash),
    status: await text(page, T('class-status')),
    phase: await text(page, T('phase-line')),
    phaseTime: await text(page, T('phase-time')),
    remaining: await text(page, T('remaining')),
    rooms: await roomsOf(page),
    children: await childrenOf(page),
    alerts: await alertsOf(page),
    noAlerts: await text(page, T('no-alerts')),
    privacy: await text(page, T('privacy-note')),
    pressed: await page.$$eval('.langs button', (n) => n.map((x) => [x.lang, x.getAttribute('aria-pressed')])),
    liveRegions: await page.evaluate(() => [...document.querySelectorAll('[aria-live]')].map((e) => [e.getAttribute('aria-live'), e.getAttribute('role'), e.textContent])),
    documentCookie: await page.evaluate(() => document.cookie),
    storage: await page.evaluate(async () => ({ local: localStorage.length, session: sessionStorage.length, databases: (await indexedDB.databases?.())?.length ?? 0, caches: (await caches.keys()).length })),
  };
  rec.fit.class = await measure(page);
  await shot(page, `${name}-class`);

  // --- the room follows the world ----------------------------------------------------------------------------------------------------
  progress(`${name}: the world`);
  await inject({ op: 'floor', room: 'main', holder: 'Lumi', since_s: 1 });
  await page.waitForSelector(`${T('floor-main')}[data-holder="Lumi"]`);
  await inject({ op: 'floor', room: 'main', holder: 'Teacher', since_s: 0 });
  await page.waitForSelector(`${T('floor-main')}[data-holder="Teacher"]`);
  await inject({ op: 'floor', room: 'main', holder: 'Child', nickname: 'Min-seo', since_s: 0 });
  await page.waitForSelector(`${T('floor-main')}[data-holder="Child"]`);
  await inject({ op: 'child', id: 'c2', present: false });
  await page.waitForSelector(`${T('child-c2')}[data-status="away"]`);
  rec.world = { rooms: await roomsOf(page), children: await childrenOf(page) };
  await inject({ op: 'child', id: 'c2', present: true });
  await page.waitForSelector(`${T('child-c2')}[data-status="ready"]`);
  await inject({ op: 'advance', seconds: 30 });
  await page.waitForFunction(() => document.querySelector('[data-testid=phase-time]')?.textContent?.includes('7:2'));
  await inject({ op: 'floor', room: 'main', holder: 'Free' });
  await page.waitForSelector(`${T('floor-main')}[data-holder="Free"]`);

  // --- commands, by mouse ---------------------------------------------------------------------------------------------------------
  progress(`${name}: commands`);
  rec.commands = {};
  rec.commands.inviteDisabledChild = { disabled: await disabled(page, 'invite-c5'), title: await page.getAttribute(T('invite-c5'), 'title'), described: await page.getAttribute(T('invite-c5'), 'aria-describedby') };
  await page.click(T('invite-c5'), { force: true }); // a refused command can be pressed: it does nothing
  rec.commands.afterRefusedClick = (await api('/_e2e/state')).commands;
  await press(page, 'invite-c1');
  await page.waitForSelector(T('result'));
  await page.waitForSelector(`${T('floor-main')}[data-holder="Child"]`);
  rec.commands.invite = { result: await text(page, T('result')), floor: await text(page, T('floor-main')), polite: await text(page, T('polite-region')) };
  await press(page, 'cmd-pause');
  await page.waitForSelector(`${T('room-main')}[data-mode="Paused"]`);
  rec.commands.pause = { rooms: await roomsOf(page), pauseDisabled: await disabled(page, 'cmd-pause'), resumeDisabled: await disabled(page, 'cmd-resume') };
  await press(page, 'cmd-resume');
  await page.waitForSelector(`${T('room-main')}[data-mode="Live"]`);
  rec.commands.resume = { resumeDisabled: await disabled(page, 'cmd-resume') };
  await press(page, 'cmd-cue');
  await page.waitForSelector(T('ladder-main'));
  rec.commands.cue = { ladder: await text(page, T('ladder-main')), drift: await text(page, T('drift-main')) };
  await press(page, 'cmd-skip');
  await page.waitForFunction(() => document.querySelector('[data-testid=phase-line]')?.textContent?.includes('3'));
  rec.commands.skip = { phase: await text(page, T('phase-line')) };
  await press(page, 'takeover-main');
  await page.waitForSelector(`${T('room-main')}[data-mode="TakenOver"]`);
  rec.commands.takeover = { rooms: await roomsOf(page), takeoverDisabled: await disabled(page, 'takeover-main'), releaseDisabled: await disabled(page, 'release-main'), why: await page.textContent(`#${await page.getAttribute(T('takeover-main'), 'aria-describedby')}`) };
  await press(page, 'release-main');
  await page.waitForSelector(`${T('room-main')}[data-mode="Live"]`);
  rec.commands.release = { rooms: await roomsOf(page) };
  // an acknowledgement went out at once, because a breakout opens only on a current one
  rec.commands.ackSent = (await api('/_e2e/state')).commands['console.ack'] ?? 0;

  // --- a breakout ----------------------------------------------------------------------------------------------------------------------
  progress(`${name}: breakout`);
  rec.breakout = { openDisabledAtFirst: await disabled(page, 'cmd-open-breakout'), why: await text(page, T('breakout-form')) };
  await page.check('input[name=member][value=c2]');
  await page.check('input[name=member][value=c3]');
  rec.breakout.openDisabledAfterPick = await disabled(page, 'cmd-open-breakout');
  rec.fit.breakoutForm = await measure(page);
  await press(page, 'cmd-open-breakout');
  await page.waitForSelector(T('room-b1'));
  rec.breakout.rooms = await roomsOf(page);
  rec.breakout.children = await childrenOf(page);
  rec.breakout.result = await text(page, T('result'));
  rec.fit.withBreakout = await measure(page);
  await shot(page, `${name}-breakout`);

  // --- alerts ---------------------------------------------------------------------------------------------------------------------------
  progress(`${name}: alerts`);
  await inject({ op: 'ack_lost', room: 'b1', id: 'a-lost' });
  await page.waitForSelector(T('alert-breakout_ack_lost'));
  await page.waitForFunction(() => document.querySelector('[data-testid=assertive-region]')?.textContent !== '');
  rec.alertLost = {
    assertive: await text(page, T('assertive-region')),
    polite: await text(page, T('polite-region')),
    alerts: await alertsOf(page),
    title: await page.title(),
    rooms: await roomsOf(page),
    focus: await page.evaluate(() => document.activeElement?.tagName ?? null),
    liveBeforeText: rec.screen.liveRegions,
  };
  rec.fit.alertLost = await measure(page);
  await shot(page, `${name}-alert-lost`);
  await inject({ op: 'alert', id: 'a-safe', kind: 'safety_hold', room: 'main', nickname: 'Ji-woo' });
  await page.waitForSelector(T('alert-safety_hold'));
  await page.waitForFunction(() => document.querySelector('[data-testid=assertive-region]')?.textContent?.length > 0);
  rec.alertSafety = { assertive: await text(page, T('assertive-region')), alerts: await alertsOf(page), rooms: await roomsOf(page), who: await text(page, T('alert-who')), resumeDisabled: await disabled(page, 'cmd-resume') };
  await inject({ op: 'alert', id: 'a-unknown', kind: 'safety_hold', room: 'main', nickname: null });
  await page.waitForFunction(() => document.querySelectorAll('[data-testid=alert-who]').length === 2);
  rec.alertSafety.unknownWho = await page.$$eval(T('alert-who'), (n) => n.map((x) => x.textContent));
  rec.fit.alertsMany = await measure(page);
  await shot(page, `${name}-alerts`);
  rec.alertSafety.beforeAck = await alertsOf(page);
  await page.click(T('ack-a-safe'));
  await page.waitForFunction(() => !document.querySelector('[data-testid=ack-a-safe]'));
  await page.click(T('ack-a-unknown'));
  await page.waitForFunction(() => !document.querySelector('[data-testid=ack-a-unknown]'));
  await page.click(T('ack-a-lost'));
  await page.waitForFunction(() => !document.querySelector('[data-testid=ack-a-lost]'));
  await page.waitForFunction(() => document.querySelector('[data-testid=no-alerts]'));
  rec.alertAcked = { alerts: await alertsOf(page), noAlerts: await text(page, T('no-alerts')), answered: await page.$$eval(T('answered-alert'), (n) => n.length), title: await page.title(), server: (await api('/_e2e/state')).commands };
  // a hand-back by the ladder, as a notice
  await inject({ op: 'alert', id: 'a-hb', kind: 'handed_back', room: 'main' });
  await page.waitForSelector(T('alert-handed_back'));
  rec.handedBack = { alerts: await alertsOf(page), assertive: await text(page, T('assertive-region')), polite: await text(page, T('polite-region')), rooms: await roomsOf(page), resumeDisabled: await disabled(page, 'cmd-resume') };
  await press(page, 'cmd-resume');
  await page.waitForSelector(`${T('room-main')}[data-mode="Live"]`);
  await page.click(T('ack-a-hb'));
  await page.waitForFunction(() => !document.querySelector('[data-testid=ack-a-hb]'));

  // --- Lumi is not in the room ----------------------------------------------------------------------------------------------------
  progress(`${name}: Lumi lost`);
  await inject({ op: 'facilitator', alive: false, age: 40 });
  await page.waitForSelector(T('facilitator-lost'));
  rec.lumiLost = { text: await text(page, T('facilitator-lost')), pauseDisabled: await disabled(page, 'cmd-pause'), takeoverDisabled: await disabled(page, 'takeover-main'), inviteDisabled: await disabled(page, 'invite-c1') };
  rec.fit.lumiLost = await measure(page);
  await inject({ op: 'facilitator', alive: true, age: 1 });
  await page.waitForFunction(() => !document.querySelector('[data-testid=facilitator-lost]'));

  // --- the stream drops and comes back; a message that cannot be read -----------------------------------------------------------
  progress(`${name}: stream`);
  const opened = (await api('/_e2e/state')).streams_opened;
  await inject({ op: 'drop' });
  await page.waitForSelector(T('connection-lost'));
  rec.dropped = { text: await text(page, T('connection-lost')), polite: await text(page, T('polite-region')), status: await text(page, T('class-status')) };
  await page.waitForFunction(() => !document.querySelector('[data-testid=connection-lost]'), null, { timeout: 15000 });
  rec.reopened = { streams: (await api('/_e2e/state')).streams_opened - opened, polite: await text(page, T('polite-region')) };
  await inject({ op: 'garbage' });
  await page.waitForSelector(T('unreadable'));
  rec.garbage = { text: await text(page, T('unreadable')), status: await text(page, T('class-status')) };
  await inject({ op: 'advance', seconds: 1 });
  await page.waitForFunction(() => !document.querySelector('[data-testid=unreadable]'));

  // --- what the view must never show ----------------------------------------------------------------------------------------------
  await inject({ op: 'leak', on: true });
  await inject({ op: 'advance', seconds: 1 });
  await inject({ op: 'child', id: 'c1', present: true });
  await page.waitForTimeout(300);
  rec.leak = { page: await body(page), html: await page.content(), canary: args.canary };
  await inject({ op: 'leak', on: false });

  // --- the keyboard ---------------------------------------------------------------------------------------------------------------------
  progress(`${name}: keyboard`);
  await page.evaluate(() => document.activeElement?.blur());
  const stops = [];
  for (let i = 0; i < 120; i += 1) {
    await page.keyboard.press('Tab');
    const id = await page.evaluate(() => {
      const e = document.activeElement;
      return e && e !== document.body ? e.getAttribute('data-testid') || `${e.tagName.toLowerCase()}:${e.value || (e.textContent || '').trim().slice(0, 12)}` : null;
    });
    if (stops.includes(id)) break;
    stops.push(id);
  }
  rec.keyboard = { stops, interactive: await page.evaluate(() => [...document.querySelectorAll('button, a[href], input, summary')].filter((e) => !e.closest('.skip') && getComputedStyle(e).display !== 'none').length) };
  const skipLink = await page.evaluate(() => document.querySelector('.skip')?.textContent ?? '');
  rec.keyboard.skip = skipLink;
  await page.focus(T('cmd-pause'));
  await page.keyboard.press('Enter');
  await page.waitForSelector(`${T('room-main')}[data-mode="Paused"]`);
  await page.focus(T('cmd-resume'));
  await page.keyboard.press('Space');
  await page.waitForSelector(`${T('room-main')}[data-mode="Live"]`);
  await page.focus(T('takeover-main'));
  await page.keyboard.press('Enter');
  await page.waitForSelector(`${T('room-main')}[data-mode="TakenOver"]`);
  await page.focus(T('release-main'));
  await page.keyboard.press('Enter');
  await page.waitForSelector(`${T('room-main')}[data-mode="Live"]`);
  await page.focus(T('invite-c1'));
  await page.keyboard.press('Space');
  await page.waitForSelector(`${T('floor-main')}[data-holder="Child"]`);
  // a refused command stays in the keyboard order and does nothing when pressed
  await page.focus(T('cmd-start'));
  const focusedRefused = await page.evaluate(() => document.activeElement?.getAttribute('data-testid'));
  const startsBefore = (await api('/_e2e/state')).commands['console.start'] ?? 0;
  await page.keyboard.press('Enter');
  await page.waitForTimeout(150);
  rec.keyboard.refused = { focused: focusedRefused, starts: ((await api('/_e2e/state')).commands['console.start'] ?? 0) - startsBefore };
  // the end asks first, and the answer to the question comes first in the focus order
  await page.focus(T('cmd-end'));
  await page.keyboard.press('Enter');
  await page.waitForSelector(T('end-confirm'));
  rec.keyboard.endFocus = await page.evaluate(() => document.activeElement?.getAttribute('data-testid'));
  rec.fit.endConfirm = await measure(page);
  await page.keyboard.press('Enter'); // the focused answer is "cancel"
  await page.waitForFunction(() => !document.querySelector('[data-testid=end-confirm]'));
  rec.keyboard.endCancelled = ((await api('/_e2e/state')).commands['console.end'] ?? 0) === 0;
  await page.focus(T('remove-c4'));
  await page.keyboard.press('Enter');
  await page.waitForSelector(T('remove-confirm'));
  rec.keyboard.removeFocus = await page.evaluate(() => document.activeElement?.getAttribute('data-testid'));
  rec.keyboard.removeTitle = await text(page, T('remove-confirm'));
  await page.keyboard.press('Tab');
  await page.keyboard.press('Enter'); // the next stop is "yes, take out"
  await page.waitForFunction(() => !document.querySelector('[data-testid=child-c4]'));
  rec.keyboard.removed = (await childrenOf(page)).map((c) => c.id);

  // --- the requests of a forger, from inside the page ---------------------------------------------------------------------------------
  progress(`${name}: forger`);
  const cuesBefore = (await api('/_e2e/state')).applied.filter((n) => n === 'console.cue' || n === 'console.pause').length;
  rec.probes = await page.evaluate(async () => {
    const csrf = document.cookie.split('; ').find((c) => c.startsWith('__Host-ark_console_csrf='))?.split('=')[1] ?? '';
    const post = (path, init) => fetch(path, { method: 'POST', credentials: 'same-origin', ...init }).then(async (r) => ({ status: r.status, body: await r.text() }));
    const json = { 'content-type': 'application/json', 'idempotency-key': 'forged-1' };
    const out = {};
    out.noToken = await post('/api/classes/class-1/pause', { headers: json, body: '{}' });
    out.wrongToken = await post('/api/classes/class-1/pause', { headers: { ...json, 'x-csrf-token': 'nope' }, body: '{}' });
    out.notJson = await post('/api/classes/class-1/pause', { headers: { 'content-type': 'text/plain', 'x-csrf-token': csrf, 'idempotency-key': 'forged-2' }, body: 'x' });
    out.noKey = await post('/api/classes/class-1/pause', { headers: { 'content-type': 'application/json', 'x-csrf-token': csrf }, body: '{}' });
    out.foreignClass = await post('/api/classes/class-3/pause', { headers: { ...json, 'x-csrf-token': csrf, 'idempotency-key': 'forged-3' }, body: '{}' });
    out.foreignView = await fetch('/api/classes/class-3/view', { credentials: 'same-origin' }).then(async (r) => ({ status: r.status, body: await r.text() }));
    out.unknownClass = await post('/api/classes/class-77/pause', { headers: { ...json, 'x-csrf-token': csrf, 'idempotency-key': 'forged-4' }, body: '{}' });
    out.unknownRoute = await post('/api/classes/class-1/explode', { headers: { ...json, 'x-csrf-token': csrf, 'idempotency-key': 'forged-5' }, body: '{}' });
    out.getOnCommand = await fetch('/api/classes/class-1/pause', { credentials: 'same-origin' }).then((r) => r.status);
    out.tooBig = await post('/api/classes/class-1/cue', { headers: { ...json, 'x-csrf-token': csrf, 'idempotency-key': 'forged-6' }, body: JSON.stringify({ kind: 'x'.repeat(9000) }) });
    out.badBody = await post('/api/classes/class-1/cue', { headers: { ...json, 'x-csrf-token': csrf, 'idempotency-key': 'forged-7' }, body: '[1,2' });
    out.otherOrigin = await fetch('http://127.0.0.1:9/never').then(() => 'allowed', () => 'blocked');
    out.inlineScriptRan = await new Promise((resolve) => {
      window.__ran = false;
      const s = document.createElement('script');
      s.textContent = 'window.__ran = true';
      document.body.appendChild(s);
      setTimeout(() => resolve(window.__ran), 100);
    });
    const policy = document.permissionsPolicy ?? document.featurePolicy;
    out.features = policy ? Object.fromEntries(['camera', 'microphone', 'geolocation'].map((name) => [name, policy.allowsFeature(name)])) : null;
    out.violations = window.__e2e.violations;
    return out;
  });
  rec.probes.forgedApplied = (await api('/_e2e/state')).applied.filter((n) => n === 'console.cue' || n === 'console.pause').length - cuesBefore;
  // a command with a known key is applied once: the same key twice from the page
  const stateBefore = await api('/_e2e/state');
  rec.idempotent = await page.evaluate(async () => {
    const csrf = document.cookie.split('; ').find((c) => c.startsWith('__Host-ark_console_csrf='))?.split('=')[1] ?? '';
    const send = () => fetch('/api/classes/class-1/rooms/main/takeover', { method: 'POST', credentials: 'same-origin', headers: { 'x-csrf-token': csrf, 'idempotency-key': 'same-act' } }).then((r) => r.status);
    return [await send(), await send()];
  });
  rec.idempotentApplied = ((await api('/_e2e/state')).commands['console.takeover'] ?? 0) - (stateBefore.commands['console.takeover'] ?? 0);
  await page.click(T('release-main'));
  await page.waitForSelector(`${T('room-main')}[data-mode="Live"]`);

  // --- the headers as the browser saw them on an API answer and on the stream -------------------------------------------------------
  rec.apiHeaders = await page.evaluate(async () => {
    const me = await fetch('/api/me');
    const view = await fetch('/api/classes/class-1/view');
    const out = { me: Object.fromEntries(me.headers.entries()), meBody: await me.json(), view: Object.fromEntries(view.headers.entries()), viewStatus: view.status };
    await view.body.cancel();
    return out;
  });

  // --- the class ends -------------------------------------------------------------------------------------------------------------------
  progress(`${name}: end`);
  await press(page, 'cmd-end');
  await page.waitForSelector(T('end-confirm'));
  await press(page, 'end-yes');
  await page.waitForFunction(() => !document.querySelector('[data-testid=remaining]'));
  rec.ended = { status: await text(page, T('class-status')), strip: await text(page, T('status-strip')), pauseDisabled: await disabled(page, 'cmd-pause'), endDisabled: await disabled(page, 'cmd-end'), skipDisabled: await disabled(page, 'cmd-skip'), inviteDisabled: await disabled(page, 'invite-c1'), result: await text(page, T('result')), server: await api('/_e2e/state') };
  rec.fit.ended = await measure(page);
  await shot(page, `${name}-ended`);

  // --- a class that is not this teacher's, and a class that is open, not started -----------------------------------------------------
  await page.goto(`${args.base}/console.html#/classes/class-3`);
  await page.waitForSelector(T('class-not-found'));
  rec.notMine = { text: await text(page, T('class-not-found')), body: await body(page) };
  await page.goto(`${args.base}/console.html#/classes/class-2`);
  await page.waitForSelector(T('class-screen'));
  await page.waitForSelector(T('cmd-start'));
  rec.open = { status: await text(page, T('class-status')), phase: await text(page, T('phase-line')), startDisabled: await disabled(page, 'cmd-start'), pauseDisabled: await disabled(page, 'cmd-pause'), skipDisabled: await disabled(page, 'cmd-skip') };
  await page.waitForFunction(() => document.querySelectorAll('[data-testid^="child-"]').length === 5);
  rec.fit.open = await measure(page);
  await page.click(T('cmd-start'));
  await page.waitForFunction(() => document.querySelector('[data-testid=phase-line]')?.textContent?.includes('1'));
  rec.started = { status: await text(page, T('class-status')), phase: await text(page, T('phase-line')), startDisabled: await disabled(page, 'cmd-start') };
  await shot(page, `${name}-started`);

  report.cookies.push(...(await context.cookies()).map((c) => ({ page: name, name: c.name, httpOnly: c.httpOnly, secure: c.secure, sameSite: c.sameSite, path: c.path, domain: c.domain })));
  report.violations.push(...(await page.evaluate(() => window.__e2e.violations)).map((v) => ({ page: name, ...v })));
  const after = await api('/_e2e/state');
  rec.streams = { opened: after.streams_opened - before.streams_opened };
  await context.close();
  progress(`${name}: done`);
}

(async () => {
  let browser;
  try {
    browser = await chromium.launch();
  } catch (error) {
    report.failure = { stage: 'launch', message: String(error.message) };
    fs.writeFileSync(args.out, JSON.stringify(report));
    return;
  }
  try {
    const flows = args.flows ?? [
      { name: 'ko-laptop', lang: 'ko', locale: 'ko-KR', viewport: { width: 1280, height: 800 } },
      { name: 'en-tablet', lang: 'en', locale: 'en-US', viewport: { width: 820, height: 1180 } },
      { name: 'en-laptop', lang: 'en', locale: 'en-US', viewport: { width: 1280, height: 800 } },
      { name: 'ko-tablet', lang: 'ko', locale: 'ko-KR', viewport: { width: 1180, height: 820 } },
    ];
    for (const spec of flows) await flow(browser, spec);
    report.done = true;
  } catch (error) {
    report.failure = { stage: 'run', message: String(error.stack ?? error).slice(0, 1500) };
  } finally {
    fs.writeFileSync(args.out, JSON.stringify(report));
    await browser.close();
  }
})();
