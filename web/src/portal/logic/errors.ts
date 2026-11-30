/** From an answer that was refused to the words for it: the plain state when there is one, else the code, else the unknown. */

import { DecodeError } from '../api/decode';
import { ApiError } from '../api/client';
import { MESSAGE_KEYS, type MessageKey } from '../i18n/messages';

const KEYS: ReadonlySet<string> = new Set(MESSAGE_KEYS);
const isKey = (value: string): value is MessageKey => KEYS.has(value);

export function messageKeyFor(error: unknown): MessageKey {
  if (error instanceof DecodeError) return 'decodeFailed';
  if (!(error instanceof ApiError)) return 'error_unknown';
  if (error.detail !== null && isKey(`state_${error.detail}`)) return `state_${error.detail}` as MessageKey;
  const byCode = `error_${error.code}`;
  return isKey(byCode) ? byCode : 'error_unknown';
}

/** Whether the thing asked for is not there (or not this household's): asking again would not change the answer. */
export const isNotFound = (error: unknown): boolean => error instanceof ApiError && error.status === 404;

/** Whether the session is gone: the screens then show the sign-in. */
export const isSignedOut = (error: unknown): boolean => error instanceof ApiError && error.status === 401;
