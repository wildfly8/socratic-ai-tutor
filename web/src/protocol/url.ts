/**
 * The only address the talk screen connects to: the `/voice` path of the origin that served it (the gateway serves the
 * built client, `create_app(hub, static_dir=...)`). It is derived from the page's own location and from nothing else (no
 * parameter, no setting), so the learner's audio cannot be sent anywhere by a link; the page's Content-Security-Policy
 * (`connect-src 'self'`) says the same to the browser.
 */

import { GATEWAY_PATH } from './limits';

const HOST = /^(?:[A-Za-z0-9_](?:[A-Za-z0-9_.-]*[A-Za-z0-9_])?|\[[0-9A-Fa-f:.]+\])(?::(\d{1,5}))?$/;

export function gatewayUrl(where: { readonly protocol: string; readonly host: string }): string | null {
  const scheme = where.protocol === 'https:' ? 'wss:' : where.protocol === 'http:' ? 'ws:' : null;
  if (scheme === null || typeof where.host !== 'string') return null;
  const match = HOST.exec(where.host);
  if (match === null) return null;
  if (match[1] !== undefined && Number(match[1]) > 65_535) return null;
  return `${scheme}//${where.host}${GATEWAY_PATH}`;
}
