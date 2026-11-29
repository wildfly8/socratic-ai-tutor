/**
 * What the tablet sends as text (contracts/voice-protocol.md): `hello`, the first frame of every connection, and
 * `talk_button`. The gateway closes the connection on a frame outside its bounds, so the encoder refuses to write one;
 * its refusals are fixed codes that never quote the token.
 */

import { MAX_TOKEN_CHARS } from './limits';

const CONNECTION_ID = /^[A-Za-z0-9_.:-]{1,100}$/;

export type Encoded =
  | { readonly ok: true; readonly text: string }
  | { readonly ok: false; readonly error: 'invalid_token' | 'invalid_connection_id' };

export function encodeHello(sessionToken: string, connectionId: string): Encoded {
  if (typeof sessionToken !== 'string' || sessionToken.length === 0 || sessionToken.length > MAX_TOKEN_CHARS) {
    return { ok: false, error: 'invalid_token' };
  }
  if (typeof connectionId !== 'string' || !CONNECTION_ID.test(connectionId)) {
    return { ok: false, error: 'invalid_connection_id' };
  }
  return { ok: true, text: JSON.stringify({ type: 'hello', session_token: sessionToken, connection_id: connectionId }) };
}

export function encodeTalkButton(down: boolean): string {
  return JSON.stringify({ type: 'talk_button', state: down ? 'down' : 'up' });
}
