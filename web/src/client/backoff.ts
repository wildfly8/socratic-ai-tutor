/**
 * The reconnection backoff of the talk screen. contracts/voice-protocol.md gives the tablet no numbers (a gateway restart
 * closes every connection and the client reconnects, specs/006-voice/invariants.md, Rehydration), so these are
 * configuration with safe defaults: the delay before attempt n is drawn between half of, and all of,
 * `min(cap, base * 2^(n-1))` ("equal jitter": tablets that lost the same gateway do not return in step, and none returns at
 * once). Ten attempts take about a minute; then the screen stops and asks a grown-up (VOX-Q8).
 */

export interface BackoffConfig {
  readonly baseMs: number;
  readonly capMs: number;
  readonly maxAttempts: number;
}

export const DEFAULT_BACKOFF: BackoffConfig = { baseMs: 500, capMs: 10_000, maxAttempts: 10 };

export function validateBackoff(config: BackoffConfig): BackoffConfig {
  const { baseMs, capMs, maxAttempts } = config;
  if (!(baseMs > 0) || !(capMs >= baseMs) || !Number.isInteger(maxAttempts) || maxAttempts < 1 || !Number.isFinite(capMs)) {
    throw new RangeError('the backoff has a positive base, a cap of at least the base and a whole number of attempts');
  }
  return config;
}

export function backoffCeilingMs(attempt: number, config: BackoffConfig): number {
  const n = typeof attempt === 'number' && Number.isFinite(attempt) && attempt >= 1 ? Math.floor(attempt) : 1;
  return Math.min(config.capMs, config.baseMs * 2 ** Math.min(n - 1, 40));
}

export function backoffDelayMs(attempt: number, config: BackoffConfig, random: () => number): number {
  const ceiling = backoffCeilingMs(attempt, config);
  const drawn = random();
  const r = typeof drawn !== 'number' || Number.isNaN(drawn) ? 0.5 : Math.min(1, Math.max(0, drawn));
  return ceiling / 2 + (r * ceiling) / 2;
}
