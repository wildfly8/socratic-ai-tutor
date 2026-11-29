/**
 * The talk screen's audio as the controller sees it: unlock (inside the tap that starts the lesson, because browsers want a
 * gesture before they let a page make sound), open the microphone, play the tutor's audio, flush it. One audio context
 * serves both directions, so that the browser's echo cancellation knows what the tablet is playing.
 */

import { createPlayer, type Player } from './player';
import { openMicrophone, type MicrophoneDeps, type MicrophoneResult } from './microphone';

export interface AudioPorts {
  unlock(): void;
  openMic(onFrame: (frame: Uint8Array<ArrayBuffer>) => void, onEnded: () => void): Promise<MicrophoneResult>;
  enqueue(samples: Int16Array): void;
  flush(): void;
  setOnDrained(callback: () => void): void;
}

export interface WebAudioDeps {
  readonly AudioContextCtor: (new () => AudioContext) | undefined;
  readonly mediaDevices: MicrophoneDeps['mediaDevices'];
  readonly workletUrl: string;
  readonly createWorkletNode?: MicrophoneDeps['createWorkletNode'];
}

export function createWebAudio(deps: WebAudioDeps): AudioPorts {
  let context: AudioContext | null = null;
  let player: Player | null = null;
  let onDrained: () => void = () => undefined;

  return {
    unlock(): void {
      if (context === null) {
        if (deps.AudioContextCtor === undefined) return;
        try {
          context = new deps.AudioContextCtor();
        } catch {
          context = null;
          return;
        }
        player = createPlayer(context, () => onDrained());
      }
      void context.resume().catch(() => undefined);
    },

    openMic(onFrame, onEnded): Promise<MicrophoneResult> {
      if (context === null) return Promise.resolve({ ok: false, error: 'unavailable' });
      const mic: MicrophoneDeps = {
        mediaDevices: deps.mediaDevices,
        context,
        workletUrl: deps.workletUrl,
        ...(deps.createWorkletNode === undefined ? {} : { createWorkletNode: deps.createWorkletNode }),
      };
      return openMicrophone(mic, onFrame, onEnded);
    },

    enqueue(samples: Int16Array): void {
      player?.enqueue(samples);
    },

    flush(): void {
      player?.flush();
    },

    setOnDrained(callback: () => void): void {
      onDrained = callback;
    },
  };
}
