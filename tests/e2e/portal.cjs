'use strict';
/*
 * The browser half of the end-to-end test of the parent portal (tests/e2e/test_portal.py runs it and judges what it reports).
 *
 * Headless Chromium on a phone-sized screen drives the page that the real portal serves, for the three kinds of person who use it:
 *   guardian  signs in, adds a minor, makes the minor's sign-in code, gives consent, sets the daily time, stops a running session (it was
 *             started by the learner's own side, here by a test route), reads a notice, looks at the progress and asks for the deletion;
 *   minor     signs in with that code and finds a screen of their own that only shows, and no screen of anyone else's;
 *   adult     creates an account, gives their own consent (no reference, no assent), sets their own daily time, looks at their progress and
 *             asks for the deletion of their own account.
 * It makes no judgement: it observes (what each screen said, what was disabled,
 * how big each control was, what the browser sent, what it kept, what it refused) and writes it as JSON to the file named by `out`.
 * Progress goes to stderr.
 *
 * Nothing here is a real learner or a real guardian: the households are the server's synthetic ones.
 */

const fs = require('node:fs');
const { chromium } = require('playwright');

const args = JSON.parse(process.argv[2]);
const report = { failure: null, flows: {}, minorProbes: {}, cookies: [], storage: {}, requests: [], console: [], pageErrors: [], violations: [], probes: {}, pages: {} };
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

async function newPage(browser, name) {
  const context = await browser.newContext({ viewport: { width: 390, height: 844 }, locale: 'en-US', deviceScaleFactor: 2, isMobile: true, hasTouch: true });
  await context.addInitScript(instrument);
  context.setDefaultTimeout(10000);
  const page = await context.newPage();
  watch(page, name);
  return { context, page };
}

const cookiesOf = async (context, name) =>
  (await context.cookies()).map((cookie) => ({ page: name, name: cookie.name, httpOnly: cookie.httpOnly, secure: cookie.secure, sameSite: cookie.sameSite, path: cookie.path, domain: cookie.domain }));

const regions = (page) =>
  page.$$eval('section.panel[aria-label]', (nodes) => nodes.map((node) => [node.getAttribute('aria-label'), [...node.querySelectorAll('li')].map((item) => item.textContent.trim())]));

async function consentScreen(page, rec) {
  rec.consent = {
    status: await text(page, '[data-testid=consent-status]'),
    scopes: await page.$$eval('[data-testid^=scope-]', (nodes) => nodes.map((node) => [node.getAttribute('data-testid'), node.checked, node.disabled])),
    scopeTitles: await page.$$eval('[data-testid^=scope-]', (nodes) => nodes.map((node) => node.parentElement.textContent.trim())),
    drafts: await page.$$eval('[data-testid=draft-badge]', (nodes) => nodes.length),
    legal: await page.$$eval('[data-testid^=legal-]', (nodes) => nodes.map((node) => [node.getAttribute('data-testid'), node.getAttribute('data-draft')])),
    processors: await page.$$eval('[data-testid=processor]', (nodes) => nodes.map((node) => node.textContent)),
    retentions: await page.$$eval('[data-testid=retention]', (nodes) => nodes.map((node) => node.textContent.trim())),
    submitDisabled: await page.isDisabled('[data-testid=submit-consent]'),
    lacking: await page.$$eval('[data-testid=lacking] li', (nodes) => nodes.map((node) => node.textContent)),
    hasReference: await page.isVisible('[data-testid=evidence]'),
    hasAssentBox: (await page.$('[data-testid=assent]')) !== null,
  };
}

async function storageOf(page) {
  return page.evaluate(async () => ({
    local: localStorage.length,
    session: sessionStorage.length,
    cookie: document.cookie,
    databases: typeof indexedDB.databases === 'function' ? (await indexedDB.databases()).length : 0,
    caches: 'caches' in window ? (await caches.keys()).length : 0,
  }));
}

async function deleteAccount(page, rec, typed, serverKey) {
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
  await page.fill('[data-testid=typed]', `  ${typed.toUpperCase()} `);
  rec.deletion.disabledRight = await page.isDisabled('[data-testid=confirm-deletion]');
  await page.click('[data-testid=confirm-deletion]');
  await page.waitForSelector('[data-testid=deletion-pending]');
  rec.deletion.pending = await text(page, '[data-testid=deletion-pending]');
  rec.deletion.result = await text(page, 'section[data-testid=deletion-screen] [data-testid=result]');
  rec.deletion.serverAfter = await api('/_e2e/state');
}

/** A minor signs in with the code that their guardian made: a screen of their own that only shows, and nothing of anyone else's. */
async function minorFlow(browser, code, learnerId) {
  const { context, page } = await newPage(browser, 'minor');
  const rec = { fit: {}, seen: [] };
  report.flows.minor = rec;
  progress('minor: sign in with a code');
  await page.goto(`${args.base}/`);
  await page.waitForSelector('[data-testid=use-invitation]');
  rec.codeButtonDisabledEmpty = await page.isDisabled('[data-testid=use-invitation]');
  await page.fill('[data-testid=invitation-code]', 'not-a-code');
  await page.click('[data-testid=use-invitation]');
  await page.waitForSelector('[data-testid=signin-problem]');
  rec.badCode = await text(page, '[data-testid=signin-problem]');
  await page.fill('[data-testid=invitation-code]', code);
  await page.click('[data-testid=use-invitation]');
  await page.waitForSelector('[data-testid=minor-nickname]');
  rec.home = {
    h1: await text(page, 'h1'),
    nickname: await text(page, '[data-testid=minor-nickname]'),
    links: await page.$$eval('main a[href]', (nodes) => nodes.map((node) => node.getAttribute('href'))),
    buttons: await page.$$eval('main button', (nodes) => nodes.map((node) => node.textContent.trim())),
    inputs: await page.$$eval('main input, main select', (nodes) => nodes.length),
  };
  rec.fit.minor = await measure(page);
  report.cookies.push(...(await cookiesOf(context, 'minor')));
  // every address of someone else's screen shows the minor's own and asks the server for nothing of anyone's
  rec.addresses = [];
  for (const hash of ['#/me', '#/me/consent', '#/me/limit', '#/me/safety', '#/me/deletion', `#/learners/${learnerId}`, `#/learners/${learnerId}/consent`, '#/learners/new']) {
    await go(page, hash);
    await page.waitForSelector('[data-testid=minor-home]');
    rec.addresses.push({ hash, screens: await page.$$eval('[data-testid=consent-screen], [data-testid=limit-screen], [data-testid=deletion-screen], [data-testid=safety-screen], [data-testid=account-page], [data-testid=home], [data-testid=new-learner]', (nodes) => nodes.length) });
  }
  report.minorProbes = await page.evaluate(async (id) => {
    const status = (path, init) => fetch(path, init).then((response) => response.status);
    return {
      learners: await status('/api/learners'),
      learner: await status(`/api/learners/${id}`),
      consent: await status('/api/self/consent'),
      limit: await status('/api/self/limit', { method: 'PUT', headers: { 'content-type': 'application/json' }, body: JSON.stringify({ minutes: 30 }) }),
      deletion: await status('/api/self/deletion', { method: 'POST' }),
      progress: await status('/api/self/progress'),
      own: await status('/api/self'),
    };
  }, learnerId);
  await api('/_e2e/progress', { learner_id: learnerId });
  await go(page, '#/me/progress');
  await page.waitForSelector('[data-testid=sessions]');
  rec.progress = { sessions: await text(page, '[data-testid=sessions]'), regions: await regions(page), back: await page.$$eval('main a[href]', (nodes) => nodes.map((node) => node.getAttribute('href'))) };
  rec.fit.progress = await measure(page);
  rec.storage = await storageOf(page);
  await page.click('[data-testid=sign-out]');
  await page.waitForSelector('[data-testid=signin]');
  rec.signOut = { hash: await page.evaluate(() => location.hash), me: await page.evaluate(() => fetch('/api/me').then((r) => r.status)) };
  await context.close();
}

async function guardianFlow(browser, { persona, nickname }) {
  const { context, page } = await newPage(browser, 'guardian');
  const rec = { fit: {}, seen: [] };
  report.flows.guardian = rec;
  const note = async (name) => rec.seen.push({ name, text: await body(page) });

  // --- sign in ------------------------------------------------------------------------------------------------------------
  progress('guardian: load');
  const response = await page.goto(`${args.base}/`);
  rec.document = { status: response.status(), headers: response.headers() };
  await page.waitForSelector(`[data-testid=persona-guardian-${persona}]`);
  rec.signin = {
    lang: await page.getAttribute('html', 'lang'),
    title: await page.title(),
    h1: await text(page, 'h1'),
    guardianPersonas: await page.$$eval('[data-testid^=persona-guardian-]', (nodes) => nodes.map((node) => node.textContent)),
    learnerPersonas: await page.$$eval('[data-testid^=persona-learner-]', (nodes) => nodes.map((node) => node.textContent)),
    focus: await page.evaluate(() => document.activeElement?.tagName ?? null),
  };
  rec.fit.signin = await measure(page);
  await page.click(`[data-testid=persona-guardian-${persona}]`);
  await page.waitForSelector('[data-testid=no-learners]');
  rec.home = {
    banner: await text(page, '[data-testid=draft-banner]'),
    noLearners: await text(page, '[data-testid=no-learners]'),
    documentCookie: await page.evaluate(() => document.cookie),
  };
  report.cookies.push(...(await cookiesOf(context, 'guardian')));
  rec.fit.home = await measure(page);

  // --- add a learner ------------------------------------------------------------------------------------------------------
  progress('guardian: add a learner');
  await page.click('a[href="#/learners/new"]');
  await page.waitForSelector('[data-testid=learner-form]');
  await page.waitForFunction(() => document.querySelectorAll('#jurisdiction option').length > 1);
  rec.fit.newLearner = await measure(page);
  rec.newLearner = {
    saveDisabled: await page.isDisabled('[data-testid=save-learner]'),
    draftBadges: await page.$$eval('[data-testid=draft-badge]', (nodes) => nodes.length),
    maxlength: await page.getAttribute('#nickname', 'maxlength'),
    jurisdictions: await page.$$eval('#jurisdiction option', (nodes) => nodes.map((node) => node.value)),
    hasBirthDate: (await page.$$('input[type=date], [name*=birth i], [id*=birth i]')).length > 0,
  };
  await page.fill('#nickname', '010-1234-5678'); // a contact detail: the server refuses it, in a plain state
  await page.selectOption('#jurisdiction', 'US');
  await page.click('[data-testid=save-learner]');
  await page.waitForSelector('[data-testid=learner-form] [data-testid=result]');
  rec.newLearner.refused = { result: await text(page, '[data-testid=learner-form] [data-testid=result]'), role: await page.getAttribute('[data-testid=learner-form] [data-testid=result]', 'role') };
  await page.fill('#nickname', nickname);
  await page.click('[data-testid=save-learner]');
  await page.waitForSelector('[data-testid=consent-line]');
  const learnerId = await page.evaluate(() => location.hash.split('/')[2]);
  rec.learner = {
    id: learnerId,
    h1: await text(page, 'h1'),
    consentLine: await text(page, '[data-testid=consent-line]'),
    sessionState: await text(page, '[data-testid=session-state]'),
    stopButtons: await page.$$eval('[data-testid=stop-session]', (nodes) => nodes.length),
    startButtons: await page.$$eval('button', (nodes) => nodes.filter((node) => /start/i.test(node.textContent)).length),
    facts: await page.$$eval('dl.facts dd', (nodes) => nodes.map((node) => node.textContent.trim())),
  };
  rec.fit.learner = await measure(page);
  await note('learner page');

  // --- the learner's sign-in code, and the minor's own side -----------------------------------------------------------------------
  progress('guardian: invitation');
  await page.click('[data-testid=make-invitation]');
  await page.waitForSelector('[data-testid=invitation-code-value]');
  const code = await text(page, '[data-testid=invitation-code-value]');
  rec.invitation = { result: await text(page, '[data-testid=invitation-result]'), codeLength: code.length };
  await minorFlow(browser, code, learnerId);
  await page.bringToFront();

  // --- consent ------------------------------------------------------------------------------------------------------------
  progress('guardian: consent');
  await page.locator(`a[href="#/learners/${learnerId}/consent"]`).first().click();
  await page.waitForSelector('[data-testid=consent-form]');
  await consentScreen(page, rec);
  rec.fit.consent = await measure(page);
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
  rec.consent.after = {
    status: await text(page, '[data-testid=consent-status]'),
    result: await text(page, 'section[data-testid=consent-screen] [data-testid=result]'),
    submit: await text(page, '[data-testid=submit-consent]'),
    given: await text(page, '[data-testid=scopes-given]'),
  };
  rec.serverAfterConsent = await api('/_e2e/state');

  // --- the daily time -----------------------------------------------------------------------------------------------------
  progress('guardian: limit');
  await go(page, `#/learners/${learnerId}/limit`);
  await page.waitForSelector('[data-testid=limit-select]');
  rec.limit = { options: await page.$$eval('[data-testid=limit-select] option', (nodes) => nodes.map((node) => node.value)), selected: await page.inputValue('[data-testid=limit-select]'), saveDisabled: await page.isDisabled('[data-testid=save-limit]') };
  rec.fit.limit = await measure(page);
  await page.selectOption('[data-testid=limit-select]', '30');
  await page.click('[data-testid=save-limit]');
  await page.waitForSelector('section[data-testid=limit-screen] [data-testid=result]');
  rec.limit.result = await text(page, 'section[data-testid=limit-screen] [data-testid=result]');
  await page.waitForFunction(() => document.querySelector('[data-testid=limit-current]').textContent.includes('30')); // the learner is read again after the save
  rec.limit.current = await text(page, '[data-testid=limit-current]');

  // --- a session that the learner started, which the guardian may stop ----------------------------------------------------------
  progress('guardian: stop a session');
  await api('/_e2e/lesson-start', { learner_id: learnerId });
  await go(page, `#/learners/${learnerId}`);
  await page.waitForSelector('[data-testid=stop-session]');
  rec.session = { state: await text(page, '[data-testid=session-state]'), server: await api('/_e2e/state') };
  rec.fit.sessionRunning = await measure(page);
  await page.click('[data-testid=stop-session]');
  await page.waitForFunction(() => document.querySelector('[data-testid=stop-session]') === null);
  rec.session.stopped = await text(page, '[data-testid=session-panel] [data-testid=result]');
  rec.session.stateAfter = await text(page, '[data-testid=session-state]');
  rec.session.serverAfterStop = await api('/_e2e/state');
  rec.session.usage = await page.$$eval('section.panel p', (nodes) => nodes.map((node) => node.textContent.trim()));

  // --- a safety notice that waits -----------------------------------------------------------------------------------------
  progress('guardian: safety');
  await api('/_e2e/safety-block', { learner_id: learnerId, cause: 'event-e2e-1' });
  await page.reload(); // the portal does not poll: a guardian who comes back to the page reads the learner again
  await page.waitForSelector('section.attention');
  rec.safety = { attention: await text(page, 'section.attention p') };
  await go(page, `#/learners/${learnerId}/safety`);
  await page.waitForSelector('[data-testid=acknowledge]');
  rec.safety.notices = await page.$$eval('[data-testid=notice] p', (nodes) => nodes.map((node) => node.textContent.trim()));
  rec.safety.draft = await page.$$eval('[data-testid=legal-safety_notice] [data-testid=draft-badge]', (nodes) => nodes.length);
  rec.safety.noId = !(await body(page)).includes('event-e2e-1');
  rec.fit.safety = await measure(page);
  await page.click('[data-testid=acknowledge]');
  await page.waitForSelector('[data-testid=no-notices]');
  rec.safety.after = await text(page, '[data-testid=no-notices]');
  await go(page, `#/learners/${learnerId}`);
  await page.waitForSelector('[data-testid=consent-line]');
  rec.safety.attentionAfter = await page.$$eval('section.attention', (nodes) => nodes.length);

  // --- the progress ---------------------------------------------------------------------------------------------------------
  progress('guardian: progress');
  await api('/_e2e/progress', { learner_id: learnerId });
  await go(page, `#/learners/${learnerId}/progress`);
  await page.waitForSelector('[data-testid=sessions]');
  rec.progress = { sessions: await text(page, '[data-testid=sessions]'), minutes: await text(page, '[data-testid=minutes]'), regions: await regions(page), report: await page.$eval('[data-testid=report-text]', (node) => node.textContent) };
  rec.fit.progress = await measure(page);

  // --- a household that is not this one's ---------------------------------------------------------------------------------------
  progress('guardian: isolation');
  await go(page, `#/learners/${args.canaryLearner}`);
  await page.waitForSelector('[data-testid=load-failed]');
  rec.isolation = { text: await text(page, '[data-testid=load-failed]'), body: await body(page) };
  await go(page, `#/learners/${args.canaryLearner}/progress`);
  await page.waitForSelector('[data-testid=load-failed]');
  rec.isolation.progress = await text(page, '[data-testid=load-failed]');

  // --- the deletion ----------------------------------------------------------------------------------------------------------------
  progress('guardian: deletion');
  await go(page, `#/learners/${learnerId}/deletion`);
  await deleteAccount(page, rec, nickname);
  await go(page, '#/');
  await page.waitForSelector(`[data-testid=learner-${learnerId}]`);
  rec.afterDeletion = { card: await text(page, `[data-testid=learner-${learnerId}]`), page: await body(page) };
  rec.fit.homeAfterDeletion = await measure(page);

  // --- what the browser holds and refuses ------------------------------------------------------------------------------------------
  rec.storage = await storageOf(page);
  rec.probes = await page.evaluate(async () => {
    const out = {};
    const post = (headers) => fetch('/api/learners', { method: 'POST', headers, body: JSON.stringify({ nickname: 'x', age_band: 'minor', jurisdiction: 'US' }) }).then((r) => r.status);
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
  report.violations.push(...(await page.evaluate(() => window.__e2e.violations)).map((violation) => ({ page: 'guardian', ...violation })));

  // --- sign out ----------------------------------------------------------------------------------------------------------------------
  progress('guardian: sign out');
  await page.click('[data-testid=sign-out]');
  await page.waitForSelector('[data-testid=signin]');
  rec.signOut = { hash: await page.evaluate(() => location.hash), me: await page.evaluate(() => fetch('/api/me').then((r) => r.status)) };
  await page.reload();
  await page.waitForSelector('[data-testid=signin]');
  rec.signOut.afterReload = await text(page, 'h1');
  await context.close();
}

/** An adult creates an account and uses it for themself: their own consent, their own daily time, their own progress, their own deletion. */
async function adultFlow(browser, { nickname }) {
  const { context, page } = await newPage(browser, 'adult');
  const rec = { fit: {}, seen: [] };
  report.flows.adult = rec;

  progress('adult: sign up');
  await page.goto(`${args.base}/`);
  await page.waitForSelector('[data-testid=create-account]');
  await page.click('[data-testid=create-account]');
  await page.waitForSelector('[data-testid=declared-adult]');
  rec.signup = {
    h1: await text(page, 'h1'),
    declared: await page.$$eval('input[name=declared]', (nodes) => nodes.map((node) => node.value)),
    fieldsBeforeChoice: await page.$$eval('[data-testid=signup-nickname]', (nodes) => nodes.length),
    help: await page.$$eval('[data-testid=legal-declaration_help]', (nodes) => nodes.length),
  };
  rec.fit.signupFirst = await measure(page);
  await page.check('[data-testid=declared-under-13]');
  await page.waitForSelector('[data-testid=legal-under_13_refusal]');
  rec.signup.under13 = { refusal: 1, submit: (await page.$$('[data-testid=signup-submit]')).length };
  await page.check('[data-testid=declared-adult]');
  await page.waitForSelector('[data-testid=signup-nickname]');
  rec.signup.zone = await page.inputValue('[data-testid=signup-zone]');
  rec.signup.submitDisabledEmpty = await page.isDisabled('[data-testid=signup-submit]');
  rec.signup.birthDate = (await page.$$('input[type=date], [name*=birth i], [id*=birth i]')).length;
  rec.fit.signup = await measure(page);
  await page.fill('[data-testid=signup-nickname]', nickname);
  await page.selectOption('[data-testid=signup-jurisdiction]', 'US');
  await page.selectOption('[data-testid=signup-channel]', 'email');
  await page.fill('[data-testid=signup-contact]', 'dana@synthetic.example');
  await page.click('[data-testid=signup-submit]');
  await page.waitForSelector('[data-testid=consent-line]');
  const me = await page.evaluate(() => fetch('/api/me').then((r) => r.json()));
  rec.me = { role: me.role, limit: me.options.limit_minutes };
  report.cookies.push(...(await cookiesOf(context, 'adult')));
  rec.account = {
    h1: await text(page, 'h1'),
    facts: await page.$$eval('dl.facts dd', (nodes) => nodes.map((node) => node.textContent.trim())),
    consentLine: await text(page, '[data-testid=consent-line]'),
    sessionPanels: await page.$$eval('[data-testid=session-panel]', (nodes) => nodes.length),
    invitationPanels: await page.$$eval('[data-testid=invitation-panel]', (nodes) => nodes.length),
    hash: await page.evaluate(() => location.hash),
  };
  rec.fit.account = await measure(page);

  progress('adult: consent');
  await page.locator('a[href="#/me/consent"]').first().click();
  await page.waitForSelector('[data-testid=consent-form]');
  await consentScreen(page, rec);
  rec.consent.introAdult = await page.$$eval('[data-testid=legal-consent_intro_adult]', (nodes) => nodes.length);
  rec.consent.introGuardian = await page.$$eval('[data-testid=legal-consent_intro_guardian]', (nodes) => nodes.length);
  rec.fit.consent = await measure(page);
  await page.check('[data-testid=scope-research]');
  rec.consent.assentAfterResearch = (await page.$$('[data-testid=assent]')).length;
  await page.check('[data-testid=notice-read]');
  await page.check('[data-testid=disclosure-read]');
  rec.consent.submitEnabled = !(await page.isDisabled('[data-testid=submit-consent]'));
  await page.click('[data-testid=submit-consent]');
  await page.waitForSelector('[data-testid=withdraw]');
  rec.consent.after = { status: await text(page, '[data-testid=consent-status]'), result: await text(page, 'section[data-testid=consent-screen] [data-testid=result]'), given: await text(page, '[data-testid=scopes-given]') };
  rec.serverAfterConsent = await api('/_e2e/state');

  progress('adult: limit');
  await go(page, '#/me/limit');
  await page.waitForSelector('[data-testid=limit-select]');
  rec.limit = { options: await page.$$eval('[data-testid=limit-select] option', (nodes) => nodes.map((node) => node.value)), selected: await page.inputValue('[data-testid=limit-select]') };
  rec.fit.limit = await measure(page);
  const pick = rec.limit.options[rec.limit.options.length - 1];
  await page.selectOption('[data-testid=limit-select]', pick);
  await page.click('[data-testid=save-limit]');
  await page.waitForSelector('section[data-testid=limit-screen] [data-testid=result]');
  await page.waitForFunction((minutes) => document.querySelector('[data-testid=limit-current]').textContent.includes(minutes), pick);
  rec.limit.picked = pick;
  rec.limit.current = await text(page, '[data-testid=limit-current]');

  progress('adult: progress');
  await api('/_e2e/progress', { learner_id: me.learner_id });
  await go(page, '#/me/progress');
  await page.waitForSelector('[data-testid=sessions]');
  rec.progress = { sessions: await text(page, '[data-testid=sessions]'), regions: await regions(page), report: await page.$eval('[data-testid=report-text]', (node) => node.textContent), back: await page.$$eval('main a[href]', (nodes) => nodes.map((node) => node.getAttribute('href'))) };
  rec.fit.progress = await measure(page);

  progress('adult: deletion');
  await go(page, '#/me/deletion');
  await deleteAccount(page, rec, nickname);
  await go(page, '#/');
  await page.waitForSelector('[data-testid=deleted-note]');
  rec.afterDeletion = { note: await text(page, '[data-testid=deleted-note]'), page: await body(page) };
  rec.fit.accountAfterDeletion = await measure(page);
  rec.storage = await storageOf(page);

  await page.click('[data-testid=sign-out]');
  await page.waitForSelector('[data-testid=signin]');
  rec.signOut = { hash: await page.evaluate(() => location.hash), me: await page.evaluate(() => fetch('/api/me').then((r) => r.status)) };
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
  await guardianFlow(browser, { persona: 'alpha', nickname: 'Dalbit' });
  await adultFlow(browser, { nickname: 'Dana' });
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
