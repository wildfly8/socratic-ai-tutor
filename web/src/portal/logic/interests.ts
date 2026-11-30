import { MESSAGE_KEYS, type Catalog, type MessageKey } from '../i18n/messages';

const KEYS: ReadonlySet<string> = new Set(MESSAGE_KEYS);

/** The words for an interest of the server's fixed list; an interest that the catalog has no words for is shown by its own id. */
export function interestLabel(t: Catalog, interest: string): string {
  const key = `interest_${interest}`;
  return KEYS.has(key) ? t[key as MessageKey] : interest;
}
