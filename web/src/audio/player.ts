/**
 * The single output queue of the tutor's synthesized audio (specs/006-voice, VOX-I1 on the tablet's side). Each chunk is
 * 16 kHz PCM16 and becomes one Web Audio buffer, scheduled on the audio clock right after the one before it, so that
 * chunks of any size join without a gap or an overlap; the first one starts a short lead after now. `flush()` is the
 * barge-in: every source, playing or waiting, is stopped on the spot and nothing of the old stream is heard again.
 * The queue says when it has played out (`onDrained`), which is how the screen knows the tutor has really stopped talking
 * (the gateway says so when it has finished *sending*, which can be well before the tablet has finished playing).
 */

import { SAMPLE_RATE } from '../protocol/limits';
import { pcm16ToFloat } from '../protocol/audio';

const LEAD_SECONDS = 0.06;

export interface Player {
  enqueue(samples: Int16Array): void;
  /** Stops everything at once. Does not call `onDrained`. */
  flush(): void;
  /** Audio still to be played, in milliseconds (the lead before the first chunk included). */
  queuedMs(): number;
}

export function createPlayer(context: AudioContext, onDrained: () => void): Player {
  const active = new Set<AudioBufferSourceNode>();
  let nextTime = 0;

  return {
    enqueue(samples: Int16Array): void {
      if (samples.length === 0) return;
      if (context.state !== 'running') void context.resume().catch(() => undefined);
      const buffer = context.createBuffer(1, samples.length, SAMPLE_RATE);
      buffer.getChannelData(0).set(pcm16ToFloat(samples));
      const source = context.createBufferSource();
      source.buffer = buffer;
      source.connect(context.destination);
      const at = Math.max(context.currentTime + LEAD_SECONDS, nextTime);
      source.onended = () => {
        active.delete(source);
        if (active.size === 0) onDrained();
      };
      active.add(source);
      source.start(at);
      nextTime = at + buffer.duration;
    },

    flush(): void {
      for (const source of active) {
        source.onended = null;
        try {
          source.stop();
        } catch {
          /* it had already stopped by itself */
        }
        try {
          source.disconnect();
        } catch {
          /* and was already disconnected */
        }
      }
      active.clear();
      nextTime = 0;
    },

    queuedMs(): number {
      return Math.max(0, (nextTime - context.currentTime) * 1000);
    },
  };
}
