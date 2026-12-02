/**
 * The CSRF token of the console. The server issues it as a cookie that script may read (`__Host-ark_console_csrf`, double submit: the same
 * value is sent back as `X-CSRF-Token`, and the server checks it against the session). This is the one place in the console that touches
 * `document.cookie`, and it reads that one cookie and writes none.
 */

export const CSRF_COOKIE = '__Host-ark_console_csrf';

export interface CsrfSource {
  read(): string | null;
}

export function readCookie(cookies: string, name: string): string | null {
  for (const part of cookies.split(';')) {
    const at = part.indexOf('=');
    if (at === -1) continue;
    if (part.slice(0, at).trim() === name) {
      const value = part.slice(at + 1).trim();
      return value === '' ? null : value;
    }
  }
  return null;
}

export const browserCsrf = (doc: { cookie: string }): CsrfSource => ({ read: () => readCookie(doc.cookie, CSRF_COOKIE) });
