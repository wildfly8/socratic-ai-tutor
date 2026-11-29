/**
 * The capture side of the talk screen as one pure chain: the microphone's blocks (mono floats at the audio context's rate)
 * are resampled to 16 kHz, converted to PCM16 and cut into frames of a whole number of 10 ms, the unit the gateway accepts
 * (contracts/voice-protocol.md). The AudioWorklet is a thin shell around it (`capture.worklet.ts`).
 */

import { FrameEncoder, floatToPcm16 } from '../protocol/audio';
import { StreamResampler } from './resampler';

export class CaptureChain {
  readonly #resampler: StreamResampler;
  readonly #frames: FrameEncoder;

  constructor(inputRate: number, frameMs = 20) {
    this.#resampler = new StreamResampler(inputRate, 16_000);
    this.#frames = new FrameEncoder(frameMs);
  }

  /** The frames (PCM16 little-endian bytes) that this block completes; the rest waits for the next block. */
  push(block: Float32Array): Uint8Array<ArrayBuffer>[] {
    return this.#frames.push(floatToPcm16(this.#resampler.process(block)));
  }
}
