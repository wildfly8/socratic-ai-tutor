import fc from 'fast-check';
import { describe, expect, it } from 'vitest';
import { DEFAULT_VOICE, VoiceDetector, rmsOfPcm16 } from '../../src/audio/voice';

const frame = (level: number, ms = 20): Int16Array => Int16Array.from({ length: ms * 16 }, (_, i) => (i % 2 === 0 ? level : -level));

describe('rmsOfPcm16', () => {
  it('is the root mean square of the samples', () => {
    expect(rmsOfPcm16(Int16Array.of(3, -3, 3, -3))).toBe(3);
    expect(rmsOfPcm16(new Int16Array(10))).toBe(0);
    expect(rmsOfPcm16(new Int16Array(0))).toBe(0);
    expect(rmsOfPcm16(Int16Array.of(-32768))).toBe(32768);
  });
});

describe('VoiceDetector: the learner’s voice heard on the tablet, used to tell a barge-in from the end of the tutor’s sentence', () => {
  it('hears nothing in silence and in a quiet room', () => {
    const detector = new VoiceDetector();
    for (let i = 0; i < 100; i++) expect(detector.push(frame(0)).voice).toBe(false);
    for (let i = 0; i < 100; i++) expect(detector.push(frame(DEFAULT_VOICE.threshold - 50)).voice).toBe(false);
  });
  it('needs a stretch of loud audio before it says voice, so a click is not a learner', () => {
    const detector = new VoiceDetector({ threshold: 500, minMs: 100, hangoverMs: 300 });
    const heard = Array.from({ length: 6 }, () => detector.push(frame(2000)).voice);
    expect(heard).toEqual([false, false, false, false, true, true]); // 5 frames of 20 ms reach 100 ms
    const click = new VoiceDetector({ threshold: 500, minMs: 100, hangoverMs: 300 });
    expect(click.push(frame(30_000)).voice).toBe(false);
    expect(click.push(frame(0)).voice).toBe(false);
    for (let i = 0; i < 20; i++) expect(click.push(frame(0)).voice).toBe(false);
  });
  it('keeps hearing through a short pause and stops after the hangover', () => {
    const detector = new VoiceDetector({ threshold: 500, minMs: 100, hangoverMs: 300 });
    for (let i = 0; i < 5; i++) detector.push(frame(2000));
    const pause = Array.from({ length: 16 }, () => detector.push(frame(0)).voice);
    expect(pause.slice(0, 14)).toEqual(Array(14).fill(true)); // 280 ms of quiet
    expect(pause[14]).toBe(false); // 300 ms
    expect(pause[15]).toBe(false);
  });
  it('counts loud audio only when it is unbroken', () => {
    const detector = new VoiceDetector({ threshold: 500, minMs: 100, hangoverMs: 300 });
    for (let round = 0; round < 10; round++) {
      detector.push(frame(2000));
      detector.push(frame(2000));
      detector.push(frame(0));
      expect(detector.push(frame(0)).voice).toBe(false);
    }
  });
  it('reports a level between 0 and 1 that grows with the loudness', () => {
    const detector = new VoiceDetector();
    const levels = [0, 200, 1000, 4000, 12_000, 32_767].map((v) => detector.push(frame(v)).level);
    for (const level of levels) expect(level).toBeGreaterThanOrEqual(0);
    for (const level of levels) expect(level).toBeLessThanOrEqual(1);
    expect(levels).toEqual([...levels].sort((a, b) => a - b));
    expect(levels[0]).toBe(0);
  });
  it('never says voice before minMs of consecutive loud audio, whatever the signal', () => {
    fc.assert(
      fc.property(fc.array(fc.tuple(fc.constantFrom(0, 100, 499, 500, 3000, 20_000), fc.constantFrom(10, 20, 40)), { maxLength: 60 }), (parts) => {
        const detector = new VoiceDetector({ threshold: 500, minMs: 100, hangoverMs: 300 });
        let loudMs = 0;
        let quietMs = 0;
        let voice = false;
        for (const [level, ms] of parts) {
          const result = detector.push(frame(level, ms)).voice;
          if (level >= 500) { loudMs += ms; quietMs = 0; } else { loudMs = 0; quietMs += ms; }
          if (!voice && loudMs >= 100) voice = true;
          else if (voice && quietMs >= 300) voice = false;
          expect(result).toBe(voice);
        }
      }),
    );
  });
  it('refuses a configuration that cannot work and forgets on reset', () => {
    expect(() => new VoiceDetector({ threshold: 0, minMs: 100, hangoverMs: 300 })).toThrow('the voice detector has a positive threshold, a positive minimum and a non-negative hangover');
    expect(() => new VoiceDetector({ threshold: 500, minMs: 0, hangoverMs: 300 })).toThrow('the voice detector has');
    expect(() => new VoiceDetector({ threshold: 500, minMs: 100, hangoverMs: -1 })).toThrow('the voice detector has');
    const detector = new VoiceDetector();
    for (let i = 0; i < 10; i++) detector.push(frame(3000));
    expect(detector.voice).toBe(true);
    detector.reset();
    expect(detector.voice).toBe(false);
  });
});
