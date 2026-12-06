/**
 * The microphone of the talk screen: the one place that asks the browser for it, and only for audio (the camera is never
 * asked for: the vision gate, specs/010-vision, is closed and opening it is the owner's decision). The constraints ask
 * for the browser's echo cancellation, noise suppression and automatic gain, which is what lets the learner interrupt the
 * tutor without the tutor's own voice reaching the gateway (VOX-D5). The audio goes through a worklet that resamples it to
 * 16 kHz and cuts it into frames of 20 ms (`capture.worklet.ts`); the frames are handed over as bytes and never stored.
 */

import { CAPTURE_FRAME_MS, CAPTURE_PROCESSOR } from './constants';

export type MicrophoneResult =
  | { readonly ok: true; readonly stop: () => void }
  | { readonly ok: false; readonly error: 'denied' | 'unavailable' };

export interface MicrophoneDeps {
  readonly mediaDevices: Pick<MediaDevices, 'getUserMedia'> | undefined;
  readonly context: AudioContext;
  /** The capture worklet's script, a file of the page's own origin (the page's policy allows no other). */
  readonly workletUrl: string;
  readonly createWorkletNode?: (context: AudioContext, name: string, options: AudioWorkletNodeOptions) => AudioWorkletNode;
}

const loaded = new WeakMap<object, Promise<void>>();
const DENIALS = new Set(['NotAllowedError', 'SecurityError', 'PermissionDeniedError']);

function isDenial(failure: unknown): boolean {
  const name = typeof failure === 'object' && failure !== null ? (failure as { name?: unknown }).name : undefined;
  return typeof name === 'string' && DENIALS.has(name);
}

export async function openMicrophone(
  deps: MicrophoneDeps,
  onFrame: (frame: Uint8Array<ArrayBuffer>) => void,
  onEnded: () => void,
): Promise<MicrophoneResult> {
  const { mediaDevices, context } = deps;
  if (mediaDevices === undefined) return { ok: false, error: 'unavailable' };

  let stream: MediaStream;
  try {
    stream = await mediaDevices.getUserMedia({ audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: true, channelCount: 1 } });
  } catch (failure) {
    return { ok: false, error: isDenial(failure) ? 'denied' : 'unavailable' };
  }
  const tracks = stream.getAudioTracks();
  const releaseTracks = (): void => {
    for (const track of tracks) {
      track.onended = null;
      track.stop();
    }
  };

  try {
    let ready = loaded.get(context);
    if (ready === undefined) {
      ready = context.audioWorklet.addModule(deps.workletUrl);
      loaded.set(context, ready);
      ready.catch(() => loaded.delete(context)); // a failed load is tried again on the next opening
    }
    await ready;
  } catch {
    releaseTracks();
    return { ok: false, error: 'unavailable' };
  }

  const makeNode = deps.createWorkletNode ?? ((ctx, name, options) => new AudioWorkletNode(ctx, name, options));
  const source = context.createMediaStreamSource(stream);
  const node = makeNode(context, CAPTURE_PROCESSOR, {
    numberOfInputs: 1,
    numberOfOutputs: 1,
    channelCount: 1,
    channelCountMode: 'explicit',
    processorOptions: { frameMs: CAPTURE_FRAME_MS },
  });
  const silence = context.createGain();
  silence.gain.value = 0; // some browsers only run a node whose output reaches the destination; this one is silent
  let live = true;
  node.port.onmessage = (event: MessageEvent) => {
    if (live) onFrame(new Uint8Array(event.data as ArrayBuffer));
  };
  source.connect(node);
  node.connect(silence);
  silence.connect(context.destination);

  const release = (): void => {
    live = false;
    node.port.onmessage = null;
    releaseTracks();
    source.disconnect();
    node.disconnect();
    silence.disconnect();
  };
  const first = tracks[0];
  if (first !== undefined) {
    first.onended = () => {
      if (!live) return;
      release();
      onEnded();
    };
  }
  return {
    ok: true,
    stop: () => {
      if (live) release();
    },
  };
}
