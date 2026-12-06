'use strict';
/*
 * The browser half of the end-to-end test of PLT-P2 A9 (tests/e2e/test_second_account.py runs it and judges what it reports): the web client keeps
 * no learner data in the browser, and the credential is a cookie that the server sets and clears, so that a second account that signs in on the
 * same browser finds nothing of the first.
 *
 * Two modes, named by `mode` in the JSON argument:
 *
 *   detector  loads each of `paths` of a stand-in server and reports what the page kept. The test serves one page that keeps nothing and one that
 *             writes to every store there is, so that the measurement below is shown to see what it is meant to see.
 *   portal    one browser context, one page. The first account (a synthetic guardian whose household holds one learner with a canary nickname) signs
 *             in, looks at its pages and signs out; the second account (an empty household) signs in on the same page, looks for what the first
 *             had, and signs out; then a fresh page of the same context is opened. At every step the driver records what the browser kept.
 *
 * It makes no judgement: it observes and writes JSON to the file named by `out`. Progress goes to stderr. Nothing here is a real person: the
 * accounts are the server's synthetic ones.
 *
 * The selectors and routes of the portal are in `PORTAL` below and nowhere else: when the portal's screens change, this is the one place to follow.
 */

const fs = require('node:fs');
const { chromium } = require('playwright');

const args = JSON.parse(process.argv[2]);
const report = { failure: null, mode: args.mode, pages: {}, steps: {}, cookies: {}, state: null, console: [], pageErrors: [] };
const started = Date.now();
const progress = (text) => process.stderr.write(`[second-account ${((Date.now() - started) / 1000).toFixed(1)}s] ${text}\n`);

/** What the portal looks like to this driver: the only place that names its screens. */
const PORTAL = {
  signIn: '[data-testid=signin]',
  persona: (name) => `[data-testid=persona-guardian-${name}]`,
  signedIn: '[data-testid=home]',
  signOut: '[data-testid=sign-out]',
  learnerCard: (id) => `[data-testid=learner-${id}]`,
  learnerPage: '[data-testid=consent-line]',
  loadFailed: '[data-testid=load-failed]',
  noLearners: '[data-testid=no-learners]',
  learnerRoute: (id) => `#/learners/${id}`,
  learnerApi: (id) => `/api/learners/${encodeURIComponent(id)}`,
  learnersApi: '/api/learners',
  meApi: '/api/me',
};
const SESSION_COOKIES = ['__Host-ark_portal_session', '__Host-ark_portal_csrf'];

/** What the page's browser keeps for this origin, by every door that script has to it. A door the browser does not have counts as -1. */
function kept(page) {
  return page.evaluate(async () => {
    const attempt = async (read) => {
      try {
        return await read();
      } catch {
        return -1;
      }
    };
    const files = async () => {
      const root = await navigator.storage.getDirectory();
      let count = 0;
      for await (const _entry of root.keys()) count += 1;
      return count;
    };
    return {
      local: await attempt(() => localStorage.length),
      session: await attempt(() => sessionStorage.length),
      cookie: await attempt(() => document.cookie),
      databases: await attempt(async () => (await indexedDB.databases()).length),
      caches: await attempt(async () => (await caches.keys()).length),
      workers: await attempt(async () => (await navigator.serviceWorker.getRegistrations()).length),
      files: await attempt(files),
      historyState: await attempt(() => history.state),
      windowName: await attempt(() => window.name),
    };
  });
}

/** The cookie jar of the context: names and flags, never a value (a value is a credential; `values` below compares two jars inside this run). */
async function jar(context) {
  const cookies = await context.cookies();
  return cookies.map((cookie) => ({
    name: cookie.name,
    httpOnly: cookie.httpOnly,
    secure: cookie.secure,
    sameSite: cookie.sameSite,
    path: cookie.path,
    domain: cookie.domain,
    session: cookie.expires === -1,
    valueLength: cookie.value.length,
  }));
}

const values = async (context) => Object.fromEntries((await context.cookies()).map((cookie) => [cookie.name, cookie.value]));

/** What the browser would write to disk for this context (Playwright's own export): cookies, and per origin local storage and IndexedDB. */
async function persisted(context) {
  const state = await context.storageState({ indexedDB: true });
  return {
    cookies: state.cookies.map((cookie) => cookie.name),
    origins: state.origins.map((origin) => ({ origin: origin.origin, local: origin.localStorage.length, indexedDB: (origin.indexedDB ?? []).length })),
  };
}

const body = (page) => page.evaluate(() => document.body.innerText);
const hash = (page) => page.evaluate(() => location.hash);
const fetched = (page, path) =>
  page.evaluate(async (address) => {
    const response = await fetch(address, { credentials: 'same-origin', cache: 'no-store', redirect: 'error' });
    const text = await response.text();
    return { status: response.status, body: text.slice(0, 2000) };
  }, path);

function watch(page, name) {
  page.on('console', (message) => report.console.push({ page: name, type: message.type(), text: message.text().slice(0, 200) }));
  page.on('pageerror', (error) => report.pageErrors.push({ page: name, message: String(error.message).slice(0, 200) }));
}

// --- the detector ------------------------------------------------------------------------------------------------------------------

async function detector(browser) {
  for (const path of args.paths) {
    progress(`detector: ${path}`);
    const context = await browser.newContext();
    const page = await context.newPage();
    watch(page, path);
    await page.goto(args.base + path);
    await page.waitForFunction(() => window.__done === true, null, { timeout: 15000 });
    report.pages[path] = { kept: await kept(page), cookies: await jar(context), persisted: await persisted(context), error: await page.evaluate(() => window.__error ?? null) };
    await context.close();
  }
}

// --- the portal --------------------------------------------------------------------------------------------------------------------

async function signIn(page, persona) {
  await page.waitForSelector(PORTAL.signIn);
  await page.click(PORTAL.persona(persona));
  await page.waitForSelector(PORTAL.signedIn);
  await page.waitForLoadState('networkidle');
}

async function signOut(page) {
  await page.click(PORTAL.signOut);
  await page.waitForSelector(PORTAL.signIn);
  await page.waitForLoadState('networkidle');
}

/** Opens a learner's page by its address, as a person pastes or follows one, and says what answered and what the page showed. */
async function open(page, id) {
  const answered = page.waitForResponse((response) => response.url().includes(PORTAL.learnerApi(id)), { timeout: 10000 }).catch(() => null);
  await page.evaluate((route) => {
    location.hash = route;
  }, PORTAL.learnerRoute(id));
  const response = await answered;
  await page.waitForSelector(`${PORTAL.learnerPage}, ${PORTAL.loadFailed}`);
  await page.waitForLoadState('networkidle');
  return {
    status: response === null ? null : response.status(),
    hash: await hash(page),
    text: await body(page),
    isLearnerPage: await page.isVisible(PORTAL.learnerPage),
    loadFailed: await page.isVisible(PORTAL.loadFailed),
  };
}

async function portal(browser) {
  const context = await browser.newContext({ viewport: { width: 390, height: 844 }, locale: 'en-US', deviceScaleFactor: 2, isMobile: true, hasTouch: true });
  context.setDefaultTimeout(10000);
  const page = await context.newPage();
  watch(page, 'portal');
  const steps = report.steps;
  const id = args.canaryLearner;

  progress('the first account signs in');
  await page.goto(`${args.base}/`);
  await signIn(page, args.first);
  const firstCookies = await values(context);
  steps.firstHome = { text: await body(page), hasCard: await page.isVisible(PORTAL.learnerCard(id)), kept: await kept(page) };
  steps.firstLearner = await open(page, id);
  steps.firstLearner.kept = await kept(page);
  report.cookies.first = await jar(context);
  steps.firstApi = { me: await fetched(page, PORTAL.meApi), learner: await fetched(page, PORTAL.learnerApi(id)) };

  progress('the first account signs out');
  await signOut(page);
  steps.afterSignOut = {
    text: await body(page),
    hash: await hash(page),
    kept: await kept(page),
    api: { me: await fetched(page, PORTAL.meApi), learner: await fetched(page, PORTAL.learnerApi(id)), learners: await fetched(page, PORTAL.learnersApi) },
  };
  report.cookies.afterSignOut = await jar(context);
  report.state = { afterFirst: await persisted(context) };
  await page.goBack().catch(() => null); // the back button: the first account's pages are not in the browser to come back to
  await page.waitForLoadState('networkidle');
  steps.afterBack = { text: await body(page), hash: await hash(page), signedOut: await page.isVisible(PORTAL.signIn) };
  await page.reload();
  await page.waitForLoadState('networkidle');
  steps.afterReload = { text: await body(page), hash: await hash(page), signedOut: await page.isVisible(PORTAL.signIn) };

  progress('the second account signs in on the same page');
  await page.evaluate(() => {
    location.hash = '#/';
  });
  await signIn(page, args.second);
  const secondCookies = await values(context);
  steps.secondHome = { text: await body(page), noLearners: await page.isVisible(PORTAL.noLearners), hasFirstCard: await page.isVisible(PORTAL.learnerCard(id)), kept: await kept(page) };
  report.cookies.second = await jar(context);
  report.cookiesChanged = Object.fromEntries(SESSION_COOKIES.map((name) => [name, firstCookies[name] !== undefined && secondCookies[name] !== undefined && firstCookies[name] !== secondCookies[name]]));
  steps.secondOpensFirstLearner = await open(page, id);
  steps.secondOpensFirstLearner.kept = await kept(page);
  steps.secondApi = { me: await fetched(page, PORTAL.meApi), learner: await fetched(page, PORTAL.learnerApi(id)), learners: await fetched(page, PORTAL.learnersApi) };

  progress('the second account signs out; a fresh page of the same context');
  await page.evaluate(() => {
    location.hash = '#/';
  });
  await signOut(page);
  steps.afterSecondSignOut = { kept: await kept(page), text: await body(page) };
  report.cookies.afterSecondSignOut = await jar(context);
  const fresh = await context.newPage();
  watch(fresh, 'fresh');
  await fresh.goto(`${args.base}/`);
  await fresh.waitForSelector(PORTAL.signIn);
  steps.fresh = { text: await body(fresh), signedOut: await fresh.isVisible(PORTAL.signIn), kept: await kept(fresh), api: { learners: await fetched(fresh, PORTAL.learnersApi), learner: await fetched(fresh, PORTAL.learnerApi(id)) } };
  report.state.afterSecond = await persisted(context);
  await context.close();
}

async function main() {
  let browser;
  try {
    browser = await chromium.launch();
  } catch (error) {
    report.failure = { stage: 'launch', message: String(error.message).slice(0, 300) };
    return;
  }
  try {
    await (args.mode === 'detector' ? detector : portal)(browser);
    report.done = true;
  } catch (error) {
    report.failure = { stage: args.mode, message: String(error.stack ?? error.message).slice(0, 1200) };
  } finally {
    await browser.close();
  }
}

main()
  .catch((error) => {
    report.failure = report.failure ?? { stage: 'driver', message: String(error.stack ?? error.message).slice(0, 1200) };
  })
  .finally(() => {
    fs.writeFileSync(args.out, JSON.stringify(report));
  });
