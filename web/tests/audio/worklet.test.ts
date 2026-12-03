import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

interface Registered {
  name: string;
  ctor: new (options?: unknown) => { process(inputs: Float32Array[][]): boolean; port: { postMessage: (data: unknown, transfer?: unknown[]) => void } };
}

const scope = globalThis as unknown as Record<string, unknown>;
let registered: Registered | null = null;
const posted: Array<{ data: ArrayBuffer; transfer: unknown[] | undefined }> = [];

class FakeProcessor {
  readonly port = { postMessage: (data: unknown, transfer?: unknown[]) => posted.push({ data: data as ArrayBuffer, transfer }) };
  constructor(readonly options?: unknown) {}
}

beforeEach(async () => {
  posted.length = 0;
  registered = null;
  scope['AudioWorkletProcessor'] = FakeProcessor;
  scope['sampleRate'] = 48_000;
  scope['registerProcessor'] = (name: string, ctor: Registered['ctor']) => { registered = { name, ctor }; };
  vi.resetModules(); // the module registers itself when it is evaluated: evaluate it again for every test
  await import('../../src/audio/capture.worklet');
});
afterEach(() => {
  delete scope['AudioWorkletProcessor'];
  delete scope['sampleRate'];
  delete scope['registerProcessor'];
});

describe('the capture worklet', () => {
  it('registers one processor, named as the microphone expects', () => {
    expect(registered?.name).toBe('socratic-capture');
  });
  it('posts frames of 20 ms as transferable buffers and keeps running', () => {
    const processor = new registered!.ctor({ processorOptions: { frameMs: 20 } });
    const block = Float32Array.from({ length: 128 }, (_, i) => 0.4 * Math.sin(i / 3));
    let keepsRunning = true;
    for (let i = 0; i < 400; i++) keepsRunning = processor.process([[block]]) && keepsRunning;
    expect(keepsRunning).toBe(true);
    expect(posted.length).toBeGreaterThan(30);
    for (const message of posted) {
      expect(message.data.byteLength).toBe(640);
      expect(message.transfer).toEqual([message.data]);
    }
  });
  it('takes the frame length from its options and defaults to 20 ms', () => {
    const processor = new registered!.ctor({ processorOptions: { frameMs: 40 } });
    const block = new Float32Array(128).fill(0.1);
    for (let i = 0; i < 200; i++) processor.process([[block]]);
    expect(posted.every((m) => m.data.byteLength === 1280)).toBe(true);
    posted.length = 0;
    const other = new registered!.ctor();
    for (let i = 0; i < 200; i++) other.process([[block]]);
    expect(posted.every((m) => m.data.byteLength === 640)).toBe(true);
  });
  it('does nothing, and does not stop, when there is no input', () => {
    const processor = new registered!.ctor();
    expect(processor.process([])).toBe(true);
    expect(processor.process([[]])).toBe(true);
    expect(processor.process([[new Float32Array(0)]])).toBe(true);
    expect(posted).toEqual([]);
  });
});
