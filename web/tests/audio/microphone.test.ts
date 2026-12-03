import { describe, expect, it } from 'vitest';
import { openMicrophone } from '../../src/audio/microphone';
import { FakeContext, FakeStream, FakeWorkletNode } from './fakes';

function setup(options: { reject?: string; noDevices?: boolean } = {}): {
  context: FakeContext;
  stream: FakeStream;
  constraints: unknown[];
  nodes: FakeWorkletNode[];
  open: (onFrame?: (frame: Uint8Array) => void, onEnded?: () => void) => ReturnType<typeof openMicrophone>;
} {
  const context = new FakeContext();
  const stream = new FakeStream();
  const constraints: unknown[] = [];
  const nodes: FakeWorkletNode[] = [];
  const mediaDevices = {
    getUserMedia: async (request: unknown) => {
      constraints.push(request);
      if (options.reject !== undefined) throw Object.assign(new Error('refused'), { name: options.reject });
      return stream as unknown as MediaStream;
    },
  };
  const open = (onFrame: (frame: Uint8Array) => void = () => undefined, onEnded: () => void = () => undefined) =>
    openMicrophone(
      {
        mediaDevices: options.noDevices ? undefined : mediaDevices,
        context: context as unknown as AudioContext,
        workletUrl: '/assets/capture.worklet-test.js',
        createWorkletNode: (_context, name, nodeOptions) => {
          const node = new FakeWorkletNode(_context, name, nodeOptions as Record<string, unknown>);
          nodes.push(node);
          return node as unknown as AudioWorkletNode;
        },
      },
      onFrame,
      onEnded,
    );
  return { context, stream, constraints, nodes, open };
}

describe('the microphone request', () => {
  it('asks for audio and nothing else, with echo cancellation, noise suppression and automatic gain', async () => {
    const { constraints, open } = setup();
    await open();
    expect(constraints.length).toBe(1);
    const request = constraints[0] as Record<string, unknown>;
    expect(Object.keys(request)).toEqual(['audio']); // the camera is never asked for (specs/010-vision, the gate is closed)
    expect(request['audio']).toEqual({ echoCancellation: true, noiseSuppression: true, autoGainControl: true, channelCount: 1 });
  });
});

describe('opening the microphone', () => {
  it('loads the capture worklet from the page’s own files and listens through a silent output', async () => {
    const { context, stream, nodes, open } = setup();
    const result = await open();
    expect(result.ok).toBe(true);
    expect(context.worklets).toEqual(['/assets/capture.worklet-test.js']);
    expect(context.mediaSources[0]!.stream).toBe(stream);
    expect(nodes[0]!.name).toBe('socratic-capture');
    expect(nodes[0]!.options).toMatchObject({ channelCount: 1, channelCountMode: 'explicit', processorOptions: { frameMs: 20 } });
    expect(context.mediaSources[0]!.connectedTo).toEqual([nodes[0]]);
    expect(context.gains[0]!.gain.value).toBe(0); // some browsers only run a node that reaches the destination; it is silent
    expect(nodes[0]!.connectedTo).toEqual([context.gains[0]]);
    expect(context.gains[0]!.connectedTo).toEqual([context.destination]);
  });
  it('loads the worklet once per context', async () => {
    const { context, open } = setup();
    const first = await open();
    if (first.ok) first.stop();
    await open();
    expect(context.worklets.length).toBe(1);
  });
  it('hands over the worklet’s frames as bytes, in order', async () => {
    const { nodes, open } = setup();
    const frames: number[][] = [];
    await open((frame) => frames.push([...frame]));
    nodes[0]!.frame(Uint8Array.of(1, 2, 3, 4));
    nodes[0]!.frame(Uint8Array.of(5, 6));
    expect(frames).toEqual([[1, 2, 3, 4], [5, 6]]);
  });
  it('lets go of everything when stopped, and stopping twice is harmless', async () => {
    const { context, stream, nodes, open } = setup();
    const frames: Uint8Array[] = [];
    const result = await open((frame) => frames.push(frame));
    expect(result.ok).toBe(true);
    if (!result.ok) return;
    result.stop();
    result.stop();
    expect(stream.tracks[0]!.stopped).toBeGreaterThanOrEqual(1);
    expect(context.mediaSources[0]!.disconnected).toBe(true);
    expect(nodes[0]!.disconnected).toBe(true);
    expect(context.gains[0]!.disconnected).toBe(true);
    nodes[0]!.frame(Uint8Array.of(1, 2)); // a late frame goes nowhere
    expect(frames).toEqual([]);
  });
  it('says when the microphone goes away by itself, once', async () => {
    const { stream, open } = setup();
    let ended = 0;
    await open(() => undefined, () => { ended += 1; });
    stream.tracks[0]!.onended?.();
    expect(ended).toBe(1);
  });
  it('does not report an ending that it caused', async () => {
    const { stream, open } = setup();
    let ended = 0;
    const result = await open(() => undefined, () => { ended += 1; });
    if (result.ok) result.stop();
    stream.tracks[0]!.onended?.();
    expect(ended).toBe(0);
  });
});

describe('when there is no microphone to open', () => {
  it('says denied when the person or the system said no', async () => {
    for (const name of ['NotAllowedError', 'SecurityError', 'PermissionDeniedError']) {
      expect(await setup({ reject: name }).open()).toEqual({ ok: false, error: 'denied' });
    }
  });
  it('says unavailable when there is none, or it cannot be read, or the page cannot ask', async () => {
    for (const name of ['NotFoundError', 'NotReadableError', 'OverconstrainedError', 'AbortError', 'TypeError', 'SomethingElse']) {
      expect(await setup({ reject: name }).open()).toEqual({ ok: false, error: 'unavailable' });
    }
    expect(await setup({ noDevices: true }).open()).toEqual({ ok: false, error: 'unavailable' });
  });
  it('lets go of the microphone it has opened when the capture worklet cannot be loaded', async () => {
    const { context, stream, open } = setup();
    context.addModuleFails = true;
    expect(await open()).toEqual({ ok: false, error: 'unavailable' });
    expect(stream.tracks[0]!.stopped).toBeGreaterThanOrEqual(1);
  });
  it('never puts the reason in the answer', async () => {
    const result = await setup({ reject: 'NotAllowedError' }).open();
    expect(JSON.stringify(result)).not.toContain('refused');
  });
});
