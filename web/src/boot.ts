/**
 * What the page does before the screen is drawn: it takes the session credential out of the address (once, into memory,
 * never to storage), says which language it speaks, and builds the browser's own versions of the session's environment.
 */

import type { Catalog, Locale } from './i18n/messages';

/**
 * The credential arrives in the address's fragment (`#token=...`), which the browser never sends to a server. It is read
 * once and the fragment is removed from the address at once, so that it is not in the history or in a bookmark. It lives
 * only in this page's memory: after a reload there is none, and the grown-up starts the lesson again (VOX-Q8).
 */
export function takeToken(win: {
  readonly location: { readonly hash: string; readonly pathname: string; readonly search: string };
  readonly history: { replaceState(data: unknown, unused: string, url?: string | null): void };
}): string | null {
  const hash = win.location.hash;
  const token = new URLSearchParams(hash.startsWith('#') ? hash.slice(1) : hash).get('token');
  if (hash !== '') win.history.replaceState(null, '', win.location.pathname + win.location.search);
  return token !== null && token !== '' ? token : null;
}

/** The page's language and title follow the catalog, so that a screen reader reads Korean as Korean. */
export function applyLanguage(doc: { documentElement: { lang: string }; title: string }, locale: Locale, catalog: Catalog): void {
  doc.documentElement.lang = locale;
  doc.title = catalog.appName;
}
