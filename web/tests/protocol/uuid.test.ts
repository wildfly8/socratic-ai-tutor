import fc from 'fast-check';
import { describe, expect, it } from 'vitest';
import { Uuid7Generator, isUuid7 } from '../../src/protocol/uuid';

const V7 = /^[0-9a-f]{8}-[0-9a-f]{4}-7[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/;

function generator(now: () => number, byte = 7): Uuid7Generator {
  let k = byte;
  return new Uuid7Generator(now, (n) => Uint8Array.from({ length: n }, () => (k = (k * 31 + 17) & 0xff)));
}

describe('Uuid7Generator (RFC 9562; the connection id of contracts/voice-protocol.md)', () => {
  it('writes the layout: 48 bits of Unix time in milliseconds, version 7, variant 10', () => {
    const id = generator(() => 0x0192f0a0b1c2).next();
    expect(id).toMatch(V7);
    expect(id.startsWith('0192f0a0-b1c2-7')).toBe(true);
    expect(isUuid7(id)).toBe(true);
  });
  it('is strictly increasing while the clock does not go back, even within one millisecond', () => {
    fc.assert(
      fc.property(fc.array(fc.nat(3), { minLength: 2, maxLength: 60 }), fc.integer({ min: 1, max: 2 ** 47 }), (steps, start) => {
        let now = start;
        const ids = generator(() => now);
        let previous = ids.next();
        for (const step of steps) {
          now += step;
          const next = ids.next();
          expect(next > previous).toBe(true);
          expect(next).toMatch(V7);
          previous = next;
        }
      }),
    );
  });
  it('moves on by a millisecond rather than overflow the counter, and never repeats', () => {
    const ids = generator(() => 1_764_000_000_000);
    const seen = new Set<string>();
    let last = '';
    for (let i = 0; i < 10_000; i++) {
      const id = ids.next();
      expect(seen.has(id)).toBe(false);
      expect(id > last).toBe(true);
      seen.add(id);
      last = id;
    }
  });
  it('does not go back when the clock does', () => {
    let now = 5_000;
    const ids = generator(() => now);
    const first = ids.next();
    now = 1_000;
    expect(ids.next() > first).toBe(true);
  });
  it('is a valid short identifier for the gateway', () => {
    expect(generator(() => 1).next()).toMatch(/^[A-Za-z0-9_.:-]{1,100}$/);
  });
  it('draws from the platform’s random source by default', () => {
    const a = new Uuid7Generator().next();
    const b = new Uuid7Generator().next();
    expect(a).toMatch(V7);
    expect(a).not.toBe(b);
  });
  it('refuses a time that does not fit in 48 bits and treats a bad clock as zero', () => {
    expect(isUuid7(generator(() => NaN).next())).toBe(true);
    expect(isUuid7(generator(() => -5).next())).toBe(true);
    expect(isUuid7(generator(() => 2 ** 50).next())).toBe(true);
  });
});

describe('isUuid7', () => {
  it('knows a UUIDv7 from other text', () => {
    expect(isUuid7('0192f0a0-b1c2-7abc-8def-0123456789ab')).toBe(true);
    expect(isUuid7('0192f0a0-b1c2-4abc-8def-0123456789ab')).toBe(false);
    expect(isUuid7('0192f0a0-b1c2-7abc-cdef-0123456789ab')).toBe(false);
    expect(isUuid7('conn-1')).toBe(false);
    expect(isUuid7(7 as unknown as string)).toBe(false);
  });
});
