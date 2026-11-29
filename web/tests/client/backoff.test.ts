import fc from 'fast-check';
import { describe, expect, it } from 'vitest';
import { DEFAULT_BACKOFF, backoffCeilingMs, backoffDelayMs, validateBackoff } from '../../src/client/backoff';

describe('the reconnection backoff', () => {
  it('doubles from the base up to the cap, and the delay is between half the ceiling and the ceiling', () => {
    const config = { baseMs: 500, capMs: 10_000, maxAttempts: 10 };
    expect([1, 2, 3, 4, 5, 6, 7, 20].map((attempt) => backoffCeilingMs(attempt, config))).toEqual([500, 1000, 2000, 4000, 8000, 10_000, 10_000, 10_000]);
    expect(backoffDelayMs(3, config, () => 0)).toBe(1000);
    expect(backoffDelayMs(3, config, () => 0.999999)).toBeCloseTo(2000, 0);
    expect(backoffDelayMs(3, config, () => 0.5)).toBe(1500);
  });
  it('is total: any attempt number and any random source give a finite delay within the cap', () => {
    fc.assert(
      fc.property(fc.anything(), fc.double({ min: 0, max: 1, noNaN: true }), (attempt, random) => {
        const delay = backoffDelayMs(attempt as number, DEFAULT_BACKOFF, () => random);
        expect(Number.isFinite(delay)).toBe(true);
        expect(delay).toBeGreaterThanOrEqual(DEFAULT_BACKOFF.baseMs / 2);
        expect(delay).toBeLessThanOrEqual(DEFAULT_BACKOFF.capMs);
      }),
    );
  });
  it('never shrinks as the attempts go on', () => {
    fc.assert(
      fc.property(fc.integer({ min: 1, max: 60 }), (attempt) => {
        expect(backoffCeilingMs(attempt + 1, DEFAULT_BACKOFF)).toBeGreaterThanOrEqual(backoffCeilingMs(attempt, DEFAULT_BACKOFF));
      }),
    );
  });
  it('keeps the whole budget of a tablet that cannot connect under about a minute and a half', () => {
    let total = 0;
    for (let attempt = 1; attempt <= DEFAULT_BACKOFF.maxAttempts; attempt++) total += backoffCeilingMs(attempt, DEFAULT_BACKOFF);
    expect(total).toBeLessThanOrEqual(90_000);
    expect(total).toBeGreaterThanOrEqual(30_000);
  });
  it('treats a random source that misbehaves as the middle', () => {
    expect(backoffDelayMs(1, DEFAULT_BACKOFF, () => NaN)).toBe(375);
    expect(backoffDelayMs(1, DEFAULT_BACKOFF, () => 7)).toBe(500);
    expect(backoffDelayMs(1, DEFAULT_BACKOFF, () => -3)).toBe(250);
  });
  it('refuses a configuration that cannot work', () => {
    expect(() => validateBackoff({ baseMs: 0, capMs: 10, maxAttempts: 1 })).toThrow('the backoff has a positive base, a cap of at least the base and a whole number of attempts');
    expect(() => validateBackoff({ baseMs: 10, capMs: 5, maxAttempts: 1 })).toThrow('the backoff has a positive base');
    expect(() => validateBackoff({ baseMs: 1, capMs: 5, maxAttempts: 0 })).toThrow('the backoff has a positive base');
    expect(() => validateBackoff({ baseMs: 1, capMs: 5, maxAttempts: 1.5 })).toThrow('the backoff has a positive base');
    expect(() => validateBackoff(DEFAULT_BACKOFF)).not.toThrow();
  });
});
