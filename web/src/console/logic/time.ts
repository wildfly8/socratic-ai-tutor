/** Times for a teacher: a duration as minutes and seconds, a moment in Pacific time (AGENTS.md: times are reported in Pacific only). */

export function clock(seconds: number): string {
  const whole = Math.max(0, Math.floor(seconds));
  const minutes = Math.floor(whole / 60);
  const rest = whole % 60;
  return `${minutes}:${rest < 10 ? '0' : ''}${rest}`;
}

const PACIFIC = 'America/Los_Angeles';

/** The time of day of an ISO moment in Pacific time, in the reader's language; the empty string for a moment that is not one. */
export function pacificTime(iso: string, locale: 'ko' | 'en'): string {
  const at = Date.parse(iso);
  if (Number.isNaN(at)) return '';
  return new Intl.DateTimeFormat(locale === 'ko' ? 'ko-KR' : 'en-US', { timeZone: PACIFIC, hour: 'numeric', minute: '2-digit', second: '2-digit' }).format(at);
}

/** Whole seconds from `since` to `now` (milliseconds), never negative. */
export const secondsSince = (since: number, now: number): number => Math.max(0, Math.floor((now - since) / 1000));
