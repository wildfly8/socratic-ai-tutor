import fc from 'fast-check';
import { describe, expect, it } from 'vitest';
import { StreamResampler } from '../../src/audio/resampler';

function sine(frequency: number, rate: number, seconds: number, amplitude = 0.5): Float32Array {
  const out = new Float32Array(Math.round(rate * seconds));
  for (let i = 0; i < out.length; i++) out[i] = amplitude * Math.sin((2 * Math.PI * frequency * i) / rate);
  return out;
}

function rms(samples: Float32Array, from: number, to: number): number {
  let sum = 0;
  for (let i = from; i < to; i++) sum += (samples[i] as number) ** 2;
  return Math.sqrt(sum / (to - from));
}

/** The level of a tone after resampling, relative to the input's, with the filter's start-up and tail left out. */
function gain(frequency: number, inputRate: number): number {
  const input = sine(frequency, inputRate, 0.5);
  const output = new StreamResampler(inputRate, 16_000).process(input);
  return rms(output, 400, output.length - 400) / rms(input, 0, input.length);
}

const RATES = [48_000, 44_100, 32_000, 24_000, 22_050, 96_000, 11_025, 8_000];

describe('StreamResampler to 16 kHz', () => {
  for (const rate of RATES) {
    it(`from ${rate} Hz: the length follows the ratio, less the filter's look-ahead of about a millisecond`, () => {
      const output = new StreamResampler(rate, 16_000).process(new Float32Array(rate)); // one second
      expect(output.length).toBeLessThanOrEqual(16_000);
      expect(output.length).toBeGreaterThanOrEqual(16_000 - 20);
    });
    it(`from ${rate} Hz: speech frequencies pass at their level`, () => {
      expect(gain(1000, rate)).toBeGreaterThan(0.98);
      expect(gain(1000, rate)).toBeLessThan(1.02);
      if (rate >= 16_000) expect(gain(6000, rate)).toBeGreaterThan(0.9);
    });
    if (rate >= 24_000) {
      it(`from ${rate} Hz: a tone above the output's Nyquist frequency is not folded into the band`, () => {
        expect(gain(10_000, rate)).toBeLessThan(0.005); // better than 46 dB
        expect(gain(11_500, rate)).toBeLessThan(0.005);
      });
    }
  }
  it('keeps a constant level constant, and silence silent', () => {
    const level = new StreamResampler(44_100, 16_000).process(new Float32Array(4410).fill(0.25));
    for (let i = 200; i < level.length; i++) expect(level[i]).toBeCloseTo(0.25, 5);
    const quiet = new StreamResampler(48_000, 16_000).process(new Float32Array(4800));
    expect(quiet.every((v) => v === 0)).toBe(true);
  });
  it('passes 16 kHz through untouched', () => {
    const input = Float32Array.from({ length: 100 }, (_, i) => Math.sin(i));
    expect([...new StreamResampler(16_000, 16_000).process(input)]).toEqual([...input]);
  });
  it('gives the same samples however the input is cut into blocks (the worklet gets 128 at a time)', () => {
    fc.assert(
      fc.property(fc.constantFrom(48_000, 44_100, 32_000, 22_050), fc.array(fc.integer({ min: 1, max: 700 }), { minLength: 1, maxLength: 20 }), (rate, cuts) => {
        const input = sine(777, rate, 0.25);
        const whole = new StreamResampler(rate, 16_000).process(input);
        const pieces = new StreamResampler(rate, 16_000);
        const parts: number[] = [];
        let at = 0;
        for (const cut of cuts) {
          const end = Math.min(input.length, at + cut);
          parts.push(...pieces.process(input.subarray(at, end)));
          at = end;
        }
        parts.push(...pieces.process(input.subarray(at)));
        expect(parts.length).toBe(whole.length);
        for (let i = 0; i < whole.length; i++) expect(Math.abs((parts[i] as number) - (whole[i] as number))).toBeLessThan(1e-6);
      }),
      { numRuns: 60 },
    );
  });
  it('stays finite and within the filter\u2019s own bound for any input in [-1, 1]', () => {
    // A windowed sinc cannot amplify by more than the sum of the absolute values of its weights: measured 1.7 to 2.04 for these
    // rates (an input made of the filter's own signs); speech overshoots by a few percent, and the PCM16 conversion clamps.
    fc.assert(
      fc.property(fc.constantFrom(48_000, 44_100, 8_000), fc.float32Array({ min: -1, max: 1, noNaN: true, minLength: 1, maxLength: 600 }), (rate, input) => {
        const output = new StreamResampler(rate, 16_000).process(input);
        for (const v of output) {
          expect(Number.isFinite(v)).toBe(true);
          expect(Math.abs(v)).toBeLessThanOrEqual(2.1);
        }
      }),
    );
  });
  it('forgets its history on reset', () => {
    const resampler = new StreamResampler(48_000, 16_000);
    const first = resampler.process(sine(500, 48_000, 0.05));
    resampler.reset();
    const again = resampler.process(sine(500, 48_000, 0.05));
    expect([...again]).toEqual([...first]);
  });
  it('refuses rates that are not positive finite numbers', () => {
    for (const rate of [0, -1, NaN, Infinity]) expect(() => new StreamResampler(rate, 16_000)).toThrow('a sample rate is a positive finite number');
    expect(() => new StreamResampler(16_000, 0)).toThrow('a sample rate is a positive finite number');
  });
});
