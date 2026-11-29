import fc from 'fast-check';
import { describe, expect, it } from 'vitest';
import { CaptureChain } from '../../src/audio/capture';
import { bytesToPcm16, isValidAudioFrameSize } from '../../src/protocol/audio';

function sine(frequency: number, rate: number, seconds: number, amplitude = 0.5): Float32Array {
  return Float32Array.from({ length: Math.round(rate * seconds) }, (_, i) => amplitude * Math.sin((2 * Math.PI * frequency * i) / rate));
}

function blocks(signal: Float32Array, size = 128): Float32Array[] {
  const out: Float32Array[] = [];
  for (let i = 0; i < signal.length; i += size) out.push(signal.subarray(i, i + size));
  return out;
}

describe('CaptureChain: the microphone’s blocks become the gateway’s frames', () => {
  it('emits frames of 20 ms (640 bytes) that the gateway accepts', () => {
    const chain = new CaptureChain(44_100);
    const frames = blocks(sine(440, 44_100, 1)).flatMap((block) => chain.push(block));
    expect(Math.abs(frames.length - 50)).toBeLessThanOrEqual(1);
    for (const frame of frames) {
      expect(frame.byteLength).toBe(640);
      expect(isValidAudioFrameSize(frame.byteLength)).toBe(true);
    }
  });
  it('carries a tone at the right pitch and level: 16 kHz PCM16 of the input', () => {
    const chain = new CaptureChain(48_000);
    const frames = blocks(sine(1000, 48_000, 0.6, 0.5)).flatMap((block) => chain.push(block));
    const samples = frames.flatMap((frame) => [...bytesToPcm16(frame)]);
    const body = samples.slice(800, samples.length - 800);
    const level = Math.sqrt(body.reduce((sum, v) => sum + v * v, 0) / body.length) / 32768;
    expect(level).toBeGreaterThan(0.5 / Math.SQRT2 - 0.01);
    expect(level).toBeLessThan(0.5 / Math.SQRT2 + 0.01);
    let crossings = 0;
    for (let i = 1; i < body.length; i++) if ((body[i - 1] as number) < 0 && (body[i] as number) >= 0) crossings += 1;
    expect(crossings / (body.length / 16_000)).toBeCloseTo(1000, -1); // one rising crossing per cycle
  });
  it('gives the same samples however the blocks are cut', () => {
    fc.assert(
      fc.property(fc.constantFrom(48_000, 44_100), fc.constantFrom(10, 20, 40), fc.integer({ min: 1, max: 600 }), (rate, frameMs, size) => {
        const signal = sine(333, rate, 0.3);
        const pcm = (frames: Uint8Array[]): number[] => frames.flatMap((frame) => [...bytesToPcm16(frame)]);
        const whole = pcm(new CaptureChain(rate, frameMs).push(signal));
        const chain = new CaptureChain(rate, frameMs);
        const cut = pcm(blocks(signal, size).flatMap((block) => chain.push(block)));
        expect(whole.length).toBeGreaterThan(0);
        expect(cut.length).toBe(whole.length);
        for (let i = 0; i < whole.length; i++) expect(Math.abs((cut[i] as number) - (whole[i] as number))).toBeLessThanOrEqual(1);
      }),
      { numRuns: 30 },
    );
  });
  it('is silent for silence', () => {
    const chain = new CaptureChain(48_000);
    const frames = blocks(new Float32Array(48_000)).flatMap((block) => chain.push(block));
    expect(frames.every((frame) => frame.every((byte) => byte === 0))).toBe(true);
  });
});
