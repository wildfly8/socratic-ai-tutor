/** From a refused call to the words for it: the server's code when the catalog has it, else the unknown. */

import { ApiError } from '../api/client';
import { MESSAGE_KEYS, type MessageKey } from '../i18n/messages';

const KEYS: ReadonlySet<string> = new Set(MESSAGE_KEYS);
const isKey = (value: string): value is MessageKey => KEYS.has(value);

export function messageKeyFor(error: unknown): MessageKey {
  if (!(error instanceof ApiError)) return 'error_unknown';
  const key = `error_${error.code.replaceAll('-', '_')}`;
  return isKey(key) ? key : 'error_unknown';
}

export const isSignedOut = (error: unknown): boolean => error instanceof ApiError && error.status === 401;
export const isNotFound = (error: unknown): boolean => error instanceof ApiError && error.status === 404;
