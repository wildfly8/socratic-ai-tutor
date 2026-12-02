import { BACKOFF_FIRST_MS, BACKOFF_MAX_MS } from './constants';

/** How long to wait before the next attempt to open the stream: 1 s, 2 s, 4 s, 8 s, then every 15 s. */
export function backoffMs(attempt: number): number {
  return Math.min(BACKOFF_MAX_MS, BACKOFF_FIRST_MS * 2 ** Math.max(0, Math.min(attempt, 10)));
}
