import fc from 'fast-check';
import { describe, expect, it } from 'vitest';
import {
  FrameEncoder,
  PcmReassembler,
  bytesToPcm16,
  floatToPcm16,
  isValidAudioFrameSize,
  pcm16ToBytes,
  pcm16ToFloat,
} from '../../src/protocol/audio';
import { bytesToHex, fixtures, hexToBytes } from '../support/fixtures';

describe('PCM16 little-endian against the bytes that Python packs', () => {
  for (const vector of fixtures.pcm16.vectors) {
    it(`writes ${vector.name} as the fixture says and reads it back`, () => {
      const samples = Int16Array.from(vector.samples);
      expect(bytesToHex(pcm16ToBytes(samples))).toBe(vector.hex);
      expect([...bytesToPcm16(hexToBytes(vector.hex))]).toEqual(vector.samples);
    });
  }
  it('converts floats by the rule that Python applies', () => {
    for (const pair of fixtures.pcm16.float_to_int16) {
      expect([pair.float, [...floatToPcm16(Float32Array.of(pair.float))]]).toEqual([pair.float, [pair.int16]]);
    }
  });
});

describe('floatToPcm16', () => {
  it('maps the ends of the range to the ends of PCM16 and silence to zero', () => {
    expect([...floatToPcm16(Float32Array.of(-1, 0, 1))]).toEqual([-32768, 0, 32767]);
  });
  it('clamps what is out of range and treats NaN as silence', () => {
    expect([...floatToPcm16(Float32Array.of(2, -2, Infinity, -Infinity, NaN))]).toEqual([32767, -32768, 32767, -32768, 0]);
  });
  it('is within half a step of the input and keeps the order of the samples', () => {
    fc.assert(
      fc.property(fc.float32Array({ min: -1, max: 1, noNaN: true, maxLength: 200 }), (input) => {
        const out = floatToPcm16(input);
        expect(out.length).toBe(input.length);
        const back = pcm16ToFloat(out);
        for (let i = 0; i < input.length; i++) {
          expect(Math.abs(back[i]! - input[i]!)).toBeLessThanOrEqual(0.5 / 32767 + 1e-7);
        }
      }),
    );
  });
  it('round-trips PCM16 through float exactly', () => {
    fc.assert(
      fc.property(fc.int16Array({ maxLength: 200 }), (samples) => {
        expect([...floatToPcm16(pcm16ToFloat(samples))]).toEqual([...samples]);
      }),
    );
  });
});

describe('PCM16 bytes', () => {
  it('round-trips any samples', () => {
    fc.assert(
      fc.property(fc.int16Array({ maxLength: 300 }), (samples) => {
        const bytes = pcm16ToBytes(samples);
        expect(bytes.length).toBe(samples.length * 2);
        expect([...bytesToPcm16(bytes)]).toEqual([...samples]);
      }),
    );
  });
  it('writes the low byte first', () => {
    expect([...pcm16ToBytes(Int16Array.of(0x0102))]).toEqual([0x02, 0x01]);
  });
  it('drops the half sample that ends an odd-length buffer', () => {
    expect([...bytesToPcm16(Uint8Array.of(1, 0, 2))]).toEqual([1]);
  });
});

describe('PcmReassembler: the gateway’s audio frames may end in the middle of a sample', () => {
  it('gives the same samples however the bytes are cut', () => {
    fc.assert(
      fc.property(fc.uint8Array({ maxLength: 400 }), fc.array(fc.nat(50), { maxLength: 30 }), (bytes, cuts) => {
        const whole = bytesToPcm16(bytes);
        const reassembler = new PcmReassembler();
        const out: number[] = [];
        let at = 0;
        for (const cut of cuts) {
          const end = Math.min(bytes.length, at + cut);
          out.push(...reassembler.push(bytes.subarray(at, end)));
          at = end;
        }
        out.push(...reassembler.push(bytes.subarray(at)));
        expect(out).toEqual([...whole]);
        expect(reassembler.pendingByte).toBe(bytes.length % 2 === 1);
      }),
    );
  });
  it('forgets a carried byte on reset', () => {
    const reassembler = new PcmReassembler();
    expect(reassembler.push(Uint8Array.of(7)).length).toBe(0);
    expect(reassembler.pendingByte).toBe(true);
    reassembler.reset();
    expect(reassembler.pendingByte).toBe(false);
    expect([...reassembler.push(Uint8Array.of(1, 0))]).toEqual([1]);
  });
  it('accepts an empty frame', () => {
    const reassembler = new PcmReassembler();
    expect(reassembler.push(new Uint8Array(0)).length).toBe(0);
  });
});

describe('FrameEncoder: the sizes the gateway accepts', () => {
  it('cuts samples into frames of a whole number of 10 ms and keeps the rest for the next call', () => {
    const encoder = new FrameEncoder(20);
    expect(encoder.push(new Int16Array(100)).length).toBe(0);
    expect(encoder.pendingSamples).toBe(100);
    const frames = encoder.push(new Int16Array(500)); // 600 samples in all: one frame of 320 and 280 left over
    expect(frames.map((f) => f.byteLength)).toEqual([640]);
    expect(encoder.pendingSamples).toBe(280);
    expect(encoder.push(new Int16Array(360)).map((f) => f.byteLength)).toEqual([640, 640]);
    expect(encoder.pendingSamples).toBe(0);
  });
  it('emits only frames the gateway accepts and the same bytes however the input is cut', () => {
    const frameMs = fc.constantFrom(10, 20, 30, 40, 100, 1000);
    fc.assert(
      fc.property(frameMs, fc.int16Array({ maxLength: 4000 }), fc.array(fc.nat(700), { maxLength: 12 }), (ms, samples, cuts) => {
        const whole = new FrameEncoder(ms);
        const expected = whole.push(samples);
        const pieces = new FrameEncoder(ms);
        const got: Uint8Array[] = [];
        let at = 0;
        for (const cut of cuts) {
          const end = Math.min(samples.length, at + cut);
          got.push(...pieces.push(samples.subarray(at, end)));
          at = end;
        }
        got.push(...pieces.push(samples.subarray(at)));
        expect(got.map((f) => bytesToHex(f))).toEqual(expected.map((f) => bytesToHex(f)));
        for (const frame of got) expect(isValidAudioFrameSize(frame.byteLength)).toBe(true);
        expect(pieces.pendingSamples).toBe(samples.length % (ms * 16));
      }),
    );
  });
  it('carries the samples in order: the bytes of the frames are the samples, little-endian', () => {
    const encoder = new FrameEncoder(10);
    const samples = Int16Array.from({ length: 480 }, (_, i) => i - 240);
    const joined = encoder.push(samples).map((f) => [...f]).flat();
    expect(joined).toEqual([...pcm16ToBytes(samples.subarray(0, 480))]);
  });
  it('refuses a frame length that is not a whole number of 10 ms up to one second', () => {
    for (const ms of [0, 5, 15, 1010, -10, 20.5, NaN]) expect(() => new FrameEncoder(ms)).toThrow('a frame is a whole number of 10 ms, from 10 ms to one second');
  });
  it('resets', () => {
    const encoder = new FrameEncoder(20);
    encoder.push(new Int16Array(10));
    encoder.reset();
    expect(encoder.pendingSamples).toBe(0);
  });
});

describe('isValidAudioFrameSize against the sizes the gateway judges', () => {
  it('agrees with the Python rule on every fixture size', () => {
    expect(fixtures.audio_frames.unit_bytes).toBe(320);
    expect(fixtures.audio_frames.max_bytes).toBe(32_000);
    for (const verdict of fixtures.audio_frames.verdicts) {
      expect([verdict.bytes, isValidAudioFrameSize(verdict.bytes)]).toEqual([verdict.bytes, verdict.accepted]);
    }
  });
  it('refuses what is not a whole number', () => {
    for (const bad of [NaN, Infinity, -320, 320.5, '320' as unknown as number]) expect(isValidAudioFrameSize(bad)).toBe(false);
  });
});
