/**
 * What the client sends as text (contracts/voice-protocol.md): `hello`, the first frame of every connection, `talk_button`,
 * `text` and `stop`. The gateway closes the connection on a frame outside its bounds, so the encoder refuses to write one;
 * its refusals are fixed codes that never quote the token or the learner's words.
 *
 * A typed message is refused here exactly where the gateway would refuse it (`protocol.py` `_typed_text`): when it holds
 * nothing but white space (by Python's rule, which also counts a few control characters that JavaScript does not), when
 * it is longer than 2000 characters (code points, so an emoji counts once), and when it cannot be written as UTF-8 (a lone
 * surrogate, which a clipboard can carry). The fixtures that the Python codecs generate hold a case of each.
 */

import { MAX_TEXT_CHARS, MAX_TOKEN_CHARS } from './limits';

const CONNECTION_ID = /^[A-Za-z0-9_.:-]{1,100}$/;
/** White space as the gateway reads it: JavaScript's, and the controls U+001C to U+001F and U+0085 that Python's `str.strip()` also removes. */
const BLANK = /^[\s\u001c-\u001f\u0085]*$/;

export type Encoded =
  | { readonly ok: true; readonly text: string }
  | { readonly ok: false; readonly error: 'invalid_token' | 'invalid_connection_id' };

export type TextError = 'blank_text' | 'text_too_long' | 'invalid_text';

export type EncodedText = { readonly ok: true; readonly text: string } | { readonly ok: false; readonly error: TextError };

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

/** Whether a string holds no lone surrogate, that is, whether it can be written as UTF-8. */
export function isWellFormed(text: string): boolean {
  for (let i = 0; i < text.length; i++) {
    const unit = text.charCodeAt(i);
    if (unit >= 0xd800 && unit <= 0xdbff) {
      const next = text.charCodeAt(i + 1);
      if (!(next >= 0xdc00 && next <= 0xdfff)) return false;
      i += 1;
    } else if (unit >= 0xdc00 && unit <= 0xdfff) {
      return false;
    }
  }
  return true;
}

/** The length of a string in characters (code points), which is how the gateway counts. */
export function characterCount(text: string): number {
  let count = 0;
  for (let i = 0; i < text.length; i++) {
    const unit = text.charCodeAt(i);
    if (unit >= 0xd800 && unit <= 0xdbff && i + 1 < text.length) {
      const next = text.charCodeAt(i + 1);
      if (next >= 0xdc00 && next <= 0xdfff) i += 1;
    }
    count += 1;
  }
  return count;
}

/** Why a typed message cannot be sent, or null when it can. */
export function textError(text: unknown): TextError | null {
  if (typeof text !== 'string' || BLANK.test(text)) return 'blank_text';
  if (text.length > 2 * MAX_TEXT_CHARS || characterCount(text) > MAX_TEXT_CHARS) return 'text_too_long';
  if (!isWellFormed(text)) return 'invalid_text';
  return null;
}

export function encodeText(text: string, pasted: boolean): EncodedText {
  const error = textError(text);
  if (error !== null) return { ok: false, error };
  return { ok: true, text: JSON.stringify({ type: 'text', text, pasted: pasted === true }) };
}

export function encodeStop(): string {
  return JSON.stringify({ type: 'stop' });
}
