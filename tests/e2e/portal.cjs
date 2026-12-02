'use strict';
/*
 * The browser half of the end-to-end test of the parent portal (tests/e2e/test_portal.py runs it and judges what it reports).
 *
 * Headless Chromium on a phone-sized screen drives the page that the real portal serves: a synthetic guardian signs in, adds a child,
 * gives consent, sets the daily time, starts and stops a lesson against a scripted tutoring service, reads a notice, looks at the progress and
 * asks for the deletion, once in Korean and once in English. It makes no judgement: it observes (what each screen said, what was disabled,
 * how big each control was, what the browser sent, what it kept, what it refused) and writes it as JSON to the file named by `out`.
 * Progress goes to stderr.
 *
 * Nothing here is a real child or a real guardian: the households are the server's synthetic ones.
 */

const fs = require('node:fs');
const { chromium } = require('playwright');

const args = JSON.parse(process.argv[2]);
const report = { failure: null, flows: {}, cookies: [], storage: {}, requests: [], console: [], pageErrors: [], violations: [], probes: {}, pages: {} };
const started = Date.now();
const progress = (text) => process.stderr.write(`[portal ${((Date.now() - started) / 1000).toFixed(1)}s] ${text}\n`);

async function api(path, body) {
  const response = await fetch(args.base + path, {
    method: body === undefined ? 'GET' : 'POST',
    headers: { 'content-type': 'application/json' },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  return response.json();
}

/** The instrument that runs in every page before the page's own scripts: it observes, it changes nothing. */
function instrument() {
  window.__e2e = { violations: [] };
  document.addEventListener('securitypolicyviolation', (event) => window.__e2e.violations.push({ directive: event.violatedDirective, blocked: event.blockedURI }));
}

function watch(page, name) {
  page.on('request', (request) => report.requests.push({ page: name, method: request.method(), url: request.url(), type: request.resourceType() }));
  page.on('console', (message) => report.console.push({ page: name, type: message.type(), text: message.text().slice(0, 200) }));
  page.on('pageerror', (error) => report.pageErrors.push({ page: name, message: String(error.message).slice(0, 200) }));
}

const text = async (page, selector) => (await page.textContent(selector))?.trim() ?? null;
const visible = (page, selector) => page.isVisible(selector);
const go = async (page, hash) => {
  await page.evaluate((value) => {
    location.hash = value;
  }, hash);
};
const body = (page) => page.evaluate(() => document.body.innerText);

/** Where everything is, against the size of the screen: a phone does not scroll sideways, and every control is big enough to touch. */
function measure(page) {
  return page.evaluate(() => {
    const root = document.documentElement;
    const shown = (element) => {
      const box = element.getBoundingClientRect();
      const style = getComputedStyle(element);
      return box.width > 0 && box.height > 0 && style.visibility !== 'hidden' && style.display !== 'none' && !element.closest('.skip');
    };
    const controls = [...document.querySelectorAll('button, a[href], select, summary, input[type=text], label.option')].filter(shown);
    const boxes = controls.map((element) => {
      const { width, height } = element.getBoundingClientRect();
      return { tag: element.tagName.toLowerCase(), label: (element.textContent || element.getAttribute('aria-label') || '').trim().slice(0, 24), width: Math.round(width), height: Math.round(height) };
    });
    return {
      viewport: [window.innerWidth, window.innerHeight],
      scrollWidth: root.scrollWidth,
      controls: boxes.length,
      small: boxes.filter((box) => box.height < 44),
      inputFonts: [...document.querySelectorAll('input[type=text], select')].map((element) => parseFloat(getComputedStyle(element).fontSize)),
      h1: document.querySelectorAll('h1').length,
      main: document.querySelectorAll('main').length,
      unlabelled: [...document.querySelectorAll('input, select')].filter((element) => !element.labels || element.labels.length === 0).map((element) => element.getAttribute('data-testid') || element.name || element.type),
    };
  });
}

async function flow(browser, { persona, locale, lang, other, nickname, interest }) {
  const context = await browser.newContext({ viewport: { width: 390, height: 844 }, locale, deviceScaleFactor: 2, isMobile: true, hasTouch: true });
  await context.addInitScript(instrument);
  context.setDefaultTimeout(10000);
  const page = await context.newPage();
  watch(page, lang);
  const rec = { fit: {}, seen: [] };
  report.flows[lang] = rec;
  const note = async (name) => rec.seen.push({ name, text: await body(page) });

  // --- sign in ------------------------------------------------------------------------------------------------------------
  progress(`${lang}: load`);
  const response = await page.goto(`${args.base}/`);
  rec.document = { status: response.status(), headers: response.headers() };
  await page.waitForSelector(`[data-testid=persona-${persona}]`);
  rec.signin = {
    lang: await page.getAttribute('html', 'lang'),
    title: await page.title(),
    h1: await text(page, 'h1'),
    personas: await page.$$eval('[data-testid^=persona-]', (nodes) => nodes.map((node) => node.textContent)),
    focus: await page.evaluate(() => document.activeElement?.tagName ?? null),
  };
  rec.fit.signin = await measure(page);
  await page.click(`[data-testid=persona-${persona}]`);
  await page.waitForSelector('[data-testid=no-children]');
  rec.home = {
    banner: await text(page, '[data-testid=draft-banner]'),
    noChildren: await text(page, '[data-testid=no-children]'),
    documentCookie: await page.evaluate(() => document.cookie),
    langPressed: await page.$$eval('.langs button', (nodes) => nodes.map((node) => [node.lang, node.getAttribute('aria-pressed')])),
  };
  report.cookies.push(...(await context.cookies()).map((cookie) => ({ page: lang, name: cookie.name, httpOnly: cookie.httpOnly, secure: cookie.secure, sameSite: cookie.sameSite, path: cookie.path, domain: cookie.domain })));
  rec.fit.home = await measure(page);

  // --- add a child --------------------------------------------------------------------------------------------------------
  progress(`${lang}: add a child`);
  await page.click('a[href="#/children/new"]');
  await page.waitForSelector('[data-testid=child-form]');
  rec.fit.newChild = await measure(page);
  rec.newChild = { saveDisabled: await page.isDisabled('[data-testid=save-child]'), draftBadges: await page.$$eval('[data-testid=draft-badge]', (nodes) => nodes.length), maxlength: await page.getAttribute('#nickname', 'maxlength') };
  await page.fill('#nickname', '010-1234-5678'); // a contact detail: the server refuses it, in a plain state
  await page.check('input[name=age][value="5"]');
  await page.click('[data-testid=save-child]');
  await page.waitForSelector('[data-testid=child-form] [data-testid=result]');
  rec.newChild.refused = { result: await text(page, '[data-testid=child-form] [data-testid=result]'), invalid: await page.getAttribute('#nickname', 'aria-invalid'), role: await page.getAttribute('[data-testid=child-form] [data-testid=result]', 'role') };
  await page.fill('#nickname', nickname);
  await page.check(`input[name=interest][value=${interest}]`);
  await page.click('[data-testid=save-child]');
  await page.waitForSelector('[data-testid=lesson-panel]');
  const childId = await page.evaluate(() => location.hash.split('/')[2]);
  rec.child = { id: childId, h1: await text(page, 'h1'), startDisabled: await page.isDisabled('[data-testid=start-lesson]'), startBlock: await text(page, '[data-testid=start-block]'), consentLine: await text(page, '[data-testid=consent-line]'), groupNote: await text(page, '[data-testid=group-not-consented]') };
  rec.fit.child = await measure(page);
  await note('child page');

  // --- consent ------------------------------------------------------------------------------------------------------------
  progress(`${lang}: consent`);
  await page.locator(`a[href="#/children/${childId}/consent"]`).first().click();
  await page.waitForSelector('[data-testid=consent-form]');
  rec.consent = {
    status: await text(page, '[data-testid=consent-status]'),
    scopes: await page.$$eval('[data-testid^=scope-]', (nodes) => nodes.map((node) => [node.getAttribute('data-testid'), node.checked, node.disabled])),
    scopeTitles: await page.$$eval('[data-testid^=scope-]', (nodes) => nodes.map((node) => node.parentElement.textContent.trim())),
    drafts: await page.$$eval('[data-testid=draft-badge]', (nodes) => nodes.length),
    legal: await page.$$eval('[data-testid^=legal-]', (nodes) => nodes.map((node) => [node.getAttribute('data-testid'), node.getAttribute('data-draft')])),
    processors: await page.$$eval('[data-testid=processor]', (nodes) => nodes.map((node) => node.textContent)),
    submitDisabled: await page.isDisabled('[data-testid=submit-consent]'),
    lacking: await page.$$eval('[data-testid=lacking] li', (nodes) => nodes.map((node) => node.textContent)),
  };
  rec.fit.consent = await measure(page);
  await page.check('[data-testid=scope-group_session]'); // the class scope: its notice and its note appear, each a draft (FAM-D27, FAM-Q13)
  rec.consent.group = {
    notice: await page.$$eval('[data-testid=classmate-notice] [data-testid^=legal-]', (nodes) => nodes.map((node) => [node.getAttribute('data-testid'), node.getAttribute('data-draft')])),
    note: await page.$$eval('[data-testid=legal-class_disclosure_note]', (nodes) => nodes.map((node) => node.getAttribute('data-draft'))),
  };
  await page.uncheck('[data-testid=scope-group_session]');
  rec.consent.groupGone = await page.$$eval('[data-testid=classmate-notice], [data-testid=legal-class_disclosure_note]', (nodes) => nodes.length);
  await page.check('[data-testid=notice-read]');
  await page.check('[data-testid=disclosure-read]');
  rec.consent.submitDisabledBeforeReference = await page.isDisabled('[data-testid=submit-consent]');
  await page.fill('[data-testid=evidence]', 'form-nobody-signed');
  await page.click('[data-testid=submit-consent]');
  await page.waitForSelector('[data-testid=consent-form] [data-testid=result]');
  rec.consent.notVerified = await text(page, '[data-testid=consent-form] [data-testid=result]');
  await page.fill('[data-testid=evidence]', 'form-synthetic-1');
  await page.click('[data-testid=submit-consent]');
  await page.waitForSelector('[data-testid=evidence]', { state: 'detached' });
  await page.waitForSelector('[data-testid=withdraw]');
  rec.consent.after = { status: await text(page, '[data-testid=consent-status]'), result: await text(page, 'section[data-testid=consent-screen] [data-testid=result]'), submit: await text(page, '[data-testid=submit-consent]'), given: await text(page, '[data-testid=scopes-given]') };
  rec.serverAfterConsent = await api('/_e2e/state');

  // --- the daily time -----------------------------------------------------------------------------------------------------
  progress(`${lang}: limit`);
  await go(page, `#/children/${childId}/limit`);
  await page.waitForSelector('[data-testid=limit-select]');
  rec.limit = { options: await page.$$eval('[data-testid=limit-select] option', (nodes) => nodes.map((node) => node.value)), selected: await page.inputValue('[data-testid=limit-select]'), saveDisabled: await page.isDisabled('[data-testid=save-limit]') };
  rec.fit.limit = await measure(page);
  await page.selectOption('[data-testid=limit-select]', '30');
  await page.click('[data-testid=save-limit]');
  await page.waitForSelector('section[data-testid=limit-screen] [data-testid=result]');
  rec.limit.result = await text(page, 'section[data-testid=limit-screen] [data-testid=result]');
  await page.waitForFunction(() => document.querySelector('[data-testid=limit-current]').textContent.includes('30')); // the child is read again after the save
  rec.limit.current = await text(page, '[data-testid=limit-current]');

  // --- a lesson -----------------------------------------------------------------------------------------------------------
  progress(`${lang}: lesson`);
  await go(page, `#/children/${childId}`);
  await page.waitForSelector('[data-testid=start-lesson]:not([disabled])');
  await page.click('[data-testid=start-lesson]');
  await page.waitForSelector('[data-testid=stop-lesson]');
  rec.lesson = { started: await text(page, '[data-testid=lesson-panel] [data-testid=result]'), state: await text(page, '[data-testid=lesson-state]'), server: await api('/_e2e/state') };
  rec.fit.lessonRunning = await measure(page);
  await page.click('[data-testid=stop-lesson]');
  await page.waitForSelector('[data-testid=start-lesson]');
  rec.lesson.stopped = await text(page, '[data-testid=lesson-panel] [data-testid=result]');
  rec.lesson.serverAfterStop = await api('/_e2e/state');
  rec.lesson.usage = await page.$$eval('section.panel p', (nodes) => nodes.map((node) => node.textContent.trim()));

  // --- a safety notice that waits -----------------------------------------------------------------------------------------
  progress(`${lang}: safety`);
  await api('/_e2e/safety-block', { child_id: childId, cause: 'event-e2e-1' });
  await page.reload(); // the portal does not poll: a guardian who comes back to the page reads the child again
  await page.waitForSelector('[data-testid=start-block]');
  rec.safety = { startDisabled: await page.isDisabled('[data-testid=start-lesson]'), block: await text(page, '[data-testid=start-block]') };
  await go(page, `#/children/${childId}/safety`);
  await page.waitForSelector('[data-testid=acknowledge]');
  rec.safety.notices = await page.$$eval('[data-testid=notice] p', (nodes) => nodes.map((node) => node.textContent.trim()));
  rec.safety.draft = await page.$$eval('[data-testid=legal-safety_notice] [data-testid=draft-badge]', (nodes) => nodes.length);
  rec.safety.noId = !(await body(page)).includes('event-e2e-1');
  rec.fit.safety = await measure(page);
  await page.click('[data-testid=acknowledge]');
  await page.waitForSelector('[data-testid=no-notices]');
  rec.safety.after = await text(page, '[data-testid=no-notices]');
  await go(page, `#/children/${childId}`);
  await page.waitForSelector('[data-testid=start-lesson]:not([disabled])');
  rec.safety.startEnabledAfter = true;

  // --- the progress ---------------------------------------------------------------------------------------------------------
  progress(`${lang}: progress`);
  await api('/_e2e/progress', { child_id: childId });
  await go(page, `#/children/${childId}/progress`);
  await page.waitForSelector('[data-testid=lessons]');
  const regions = async () => page.$$eval('section.panel[aria-label]', (nodes) => nodes.map((node) => [node.getAttribute('aria-label'), [...node.querySelectorAll('li')].map((item) => item.textContent.trim())]));
  rec.progress = { lessons: await text(page, '[data-testid=lessons]'), minutes: await text(page, '[data-testid=minutes]'), regions: await regions(), report: await page.$eval('[data-testid=report-text]', (node) => node.textContent), lang: await page.getAttribute('html', 'lang') };
  rec.fit.progress = await measure(page);
  const firstDay = await text(page, 'time');
  await page.click(`[data-testid=lang-${other}]`);
  await page.waitForFunction((before) => document.querySelector('time') !== null && document.querySelector('time').textContent.trim() !== before && document.querySelector('[data-testid=report-text]') !== null, firstDay);
  rec.progressOther = { lang: await page.getAttribute('html', 'lang'), regions: await regions(), report: await page.$eval('[data-testid=report-text]', (node) => node.textContent), asked: report.requests.filter((request) => request.page === lang && request.url.includes('/progress?lang=')).map((request) => request.url.split('lang=')[1]) };
  await page.click(`[data-testid=lang-${lang}]`);
  await page.waitForFunction((before) => document.querySelector('time')?.textContent.trim() === before, firstDay); // the screen reads the report again: no day is shown until it has

  // --- a household that is not this one's ---------------------------------------------------------------------------------------
  progress(`${lang}: isolation`);
  await go(page, `#/children/${args.canaryChild}`);
  await page.waitForSelector('[data-testid=load-failed]');
  rec.isolation = { text: await text(page, '[data-testid=load-failed]'), body: await body(page) };
  await go(page, `#/children/${args.canaryChild}/progress`);
  await page.waitForSelector('[data-testid=load-failed]');
  rec.isolation.progress = await text(page, '[data-testid=load-failed]');

  // --- the deletion ----------------------------------------------------------------------------------------------------------------
  progress(`${lang}: deletion`);
  await go(page, `#/children/${childId}/deletion`);
  await page.waitForSelector('[data-testid=request-deletion]');
  rec.deletion = { info: await page.$$eval('[data-testid=legal-deletion_info] [data-testid=draft-badge]', (nodes) => nodes.length) };
  rec.fit.deletion = await measure(page);
  await page.click('[data-testid=request-deletion]');
  await page.waitForSelector('[data-testid=deletion-form]');
  rec.deletion.prompt = await text(page, '#deletion-prompt');
  rec.deletion.disabledEmpty = await page.isDisabled('[data-testid=confirm-deletion]');
  await page.fill('[data-testid=typed]', 'not the nickname');
  rec.deletion.disabledWrong = await page.isDisabled('[data-testid=confirm-deletion]');
  rec.deletion.serverBefore = await api('/_e2e/state');
  await page.fill('[data-testid=typed]', `  ${nickname.toUpperCase()} `);
  rec.deletion.disabledRight = await page.isDisabled('[data-testid=confirm-deletion]');
  await page.click('[data-testid=confirm-deletion]');
  await page.waitForSelector('[data-testid=deletion-pending]');
  rec.deletion.pending = await text(page, '[data-testid=deletion-pending]');
  rec.deletion.result = await text(page, 'section[data-testid=deletion-screen] [data-testid=result]');
  rec.deletion.serverAfter = await api('/_e2e/state');
  await go(page, '#/');
  await page.waitForSelector(`[data-testid=child-${childId}]`);
  rec.afterDeletion = { card: await text(page, `[data-testid=child-${childId}]`), page: await body(page) };
  rec.fit.homeAfterDeletion = await measure(page);

  // --- what the browser holds and refuses ------------------------------------------------------------------------------------------
  rec.storage = await page.evaluate(async () => ({
    local: localStorage.length,
    session: sessionStorage.length,
    cookie: document.cookie,
    databases: typeof indexedDB.databases === 'function' ? (await indexedDB.databases()).length : 0,
    caches: 'caches' in window ? (await caches.keys()).length : 0,
  }));
  rec.probes = await page.evaluate(async () => {
    const out = {};
    const post = (headers) => fetch('/api/children', { method: 'POST', headers, body: JSON.stringify({ nickname: 'x', age_band: 5 }) }).then((r) => r.status);
    out.noToken = await post({ 'content-type': 'application/json' });
    out.wrongToken = await post({ 'content-type': 'application/json', 'x-csrf-token': 'forged' });
    out.notJson = await post({ 'content-type': 'text/plain' });
    window.__x = undefined;
    const inline = document.createElement('script');
    inline.textContent = 'window.__x = 1';
    document.head.appendChild(inline);
    out.inlineScriptRan = window.__x === 1;
    out.otherOrigin = await fetch('http://127.0.0.1:9/never').then(() => 'allowed', () => 'blocked');
    const policy = document.permissionsPolicy ?? document.featurePolicy;
    out.features = policy ? Object.fromEntries(['camera', 'microphone', 'geolocation'].map((name) => [name, policy.allowsFeature(name)])) : null;
    await new Promise((resolve) => setTimeout(resolve, 100));
    out.violations = window.__e2e.violations;
    return out;
  });
  report.violations.push(...(await page.evaluate(() => window.__e2e.violations)).map((violation) => ({ page: lang, ...violation })));

  // --- sign out ----------------------------------------------------------------------------------------------------------------------
  progress(`${lang}: sign out`);
  await page.click('[data-testid=sign-out]');
  await page.waitForSelector('[data-testid=signin]');
  rec.signOut = { hash: await page.evaluate(() => location.hash), me: await page.evaluate(() => fetch('/api/me').then((r) => r.status)) };
  await page.reload();
  await page.waitForSelector('[data-testid=signin]');
  rec.signOut.afterReload = await text(page, 'h1');
  await context.close();
}

let browser = null;

async function main() {
  try {
    browser = await chromium.launch({ args: ['--no-sandbox'] });
  } catch (error) {
    report.failure = { stage: 'launch', message: String(error.message).slice(0, 300) };
    return;
  }
  await flow(browser, { persona: 'alpha', locale: 'ko-KR', lang: 'ko', other: 'en', nickname: 'Bori', interest: 'music' });
  await flow(browser, { persona: 'beta', locale: 'en-US', lang: 'en', other: 'ko', nickname: 'Dalbit', interest: 'animals' });
  report.done = true;
}

main()
  .catch((error) => {
    report.failure = { stage: 'run', message: String(error && error.stack ? error.stack : error).slice(0, 1500) };
  })
  .finally(async () => {
    if (browser !== null) await browser.close();
    report.elapsed = (Date.now() - started) / 1000;
    fs.writeFileSync(args.out, JSON.stringify(report));
    process.exit(0);
  });
