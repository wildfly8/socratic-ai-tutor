/**
 * The learner's voice, heard locally on the tablet from the frames that are about to be sent (loudness by root mean square,
 * with a minimum stretch and a hangover). It decides nothing about the lesson: the gateway's detector decides when the
 * learner has started and stopped (VOX-D14). The tablet uses it for two things only: to tell a barge-in (the gateway stopped
 * the tutor because the learner spoke) from the natural end of the tutor's sentence when the tablet still holds audio that
 * the gateway has finished sending, and to show the microphone's level. The threshold is the gateway's development
 * detector's (RMS 500 of 32768) until real tablets say otherwise (VOX-Q2).
 */

export interface VoiceConfig {
  readonly threshold: number; // root mean square on the 16-bit scale
  readonly minMs: number; // consecutive loud audio before it is voice
  readonly hangoverMs: number; // consecutive quiet audio before it is not
}

export const DEFAULT_VOICE: VoiceConfig = { threshold: 500, minMs: 100, hangoverMs: 300 };

export function rmsOfPcm16(samples: Int16Array): number {
  if (samples.length === 0) return 0;
  let sum = 0;
  for (let i = 0; i < samples.length; i++) sum += (samples[i] as number) ** 2;
  return Math.sqrt(sum / samples.length);
}

export class VoiceDetector {
  readonly #config: VoiceConfig;
  #loudMs = 0;
  #quietMs = 0;
  #voice = false;

  constructor(config: VoiceConfig = DEFAULT_VOICE) {
    if (!(config.threshold > 0) || !(config.minMs > 0) || !(config.hangoverMs >= 0)) {
      throw new RangeError('the voice detector has a positive threshold, a positive minimum and a non-negative hangover');
    }
    this.#config = config;
  }

  get voice(): boolean {
    return this.#voice;
  }

  /** One frame of PCM16 samples: whether voice is heard now, and the frame's level from 0 to 1 for the indicator. */
  push(samples: Int16Array): { voice: boolean; level: number } {
    const ms = samples.length / 16;
    const rms = rmsOfPcm16(samples);
    if (rms >= this.#config.threshold) {
      this.#loudMs += ms;
      this.#quietMs = 0;
      if (!this.#voice && this.#loudMs >= this.#config.minMs) this.#voice = true;
    } else {
      this.#loudMs = 0;
      this.#quietMs += ms;
      if (this.#voice && this.#quietMs >= this.#config.hangoverMs) this.#voice = false;
    }
    return { voice: this.#voice, level: Math.min(1, Math.sqrt(rms / 8000)) };
  }

  reset(): void {
    this.#loudMs = 0;
    this.#quietMs = 0;
    this.#voice = false;
  }
}
