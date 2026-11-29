import { describe, expect, it } from 'vitest';
import { createWebAudio } from '../../src/audio/webaudio';
import { FakeContext, FakeStream } from './fakes';

function setup(options: { noContext?: boolean; contextThrows?: boolean } = {}): { contexts: FakeContext[]; audio: ReturnType<typeof createWebAudio>; asked: unknown[] } {
  const contexts: FakeContext[] = [];
  const asked: unknown[] = [];
  const stream = new FakeStream();
  class Context extends FakeContext {
    constructor() {
      super();
      if (options.contextThrows) throw new Error('NotSupportedError');
      contexts.push(this);
    }
  }
  const audio = createWebAudio({
    AudioContextCtor: options.noContext ? undefined : (Context as unknown as new () => AudioContext),
    mediaDevices: { getUserMedia: async (request: unknown) => { asked.push(request); return stream as unknown as MediaStream; } },
    workletUrl: '/assets/w.js',
    createWorkletNode: (_context, _name, _options) => ({ port: { onmessage: null }, connect: () => undefined, disconnect: () => undefined }) as unknown as AudioWorkletNode,
  });
  return { contexts, audio, asked };
}

describe('the browser audio of the talk screen', () => {
  it('creates the audio context when unlocked, once, and resumes it', () => {
    const { contexts, audio } = setup();
    audio.unlock();
    audio.unlock();
    expect(contexts.length).toBe(1);
    expect(contexts[0]!.resumes).toBeGreaterThanOrEqual(1);
  });
  it('cannot open the microphone before the audio is unlocked, and does not ask for it', async () => {
    const { audio, asked } = setup();
    expect(await audio.openMic(() => undefined, () => undefined)).toEqual({ ok: false, error: 'unavailable' });
    expect(asked).toEqual([]);
  });
  it('opens the microphone and plays the tutor through the same context once unlocked', async () => {
    const { contexts, audio, asked } = setup();
    audio.unlock();
    const result = await audio.openMic(() => undefined, () => undefined);
    expect(result.ok).toBe(true);
    expect(asked.length).toBe(1);
    audio.enqueue(new Int16Array(160).fill(5));
    expect(contexts[0]!.sources.length).toBe(1);
    audio.flush();
    expect(contexts[0]!.sources[0]!.stops).toBe(1);
  });
  it('tells the screen when the queue has played out', () => {
    const { contexts, audio } = setup();
    let drained = 0;
    audio.setOnDrained(() => { drained += 1; });
    audio.unlock();
    audio.enqueue(new Int16Array(160));
    contexts[0]!.sources[0]!.end();
    expect(drained).toBe(1);
  });
  it('does nothing, and does not throw, without Web Audio', async () => {
    for (const options of [{ noContext: true }, { contextThrows: true }]) {
      const { audio } = setup(options);
      expect(() => { audio.unlock(); audio.enqueue(new Int16Array(160)); audio.flush(); }).not.toThrow();
      expect(await audio.openMic(() => undefined, () => undefined)).toEqual({ ok: false, error: 'unavailable' });
    }
  });
  it('plays nothing that arrives before it is unlocked', () => {
    const { contexts, audio } = setup();
    audio.enqueue(new Int16Array(160));
    expect(contexts.length).toBe(0);
  });
});
