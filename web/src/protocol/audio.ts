/**
 * The audio of contracts/voice-protocol.md: 16 kHz mono PCM16, little-endian, in both directions. The tablet's frames
 * are a whole number of 10 ms (320 bytes), at most one second; a frame outside that closes the connection. The tutor's
 * frames may be any length and may end in the middle of a sample, so the tablet joins them (`PcmReassembler`).
 *
 * Float samples (Web Audio) become PCM16 by one rule that the Python fixtures pin: clamp to [-1, 1], scale by 32768 below
 * zero and by 32767 above, round half up, NaN is silence. `pcm16ToFloat` is its inverse, so PCM16 survives the trip.
 */

import { BYTES_PER_SAMPLE, FRAME_UNIT_BYTES, MAX_AUDIO_FRAME_BYTES, SAMPLES_PER_10_MS } from './limits';

export function floatToPcm16(input: Float32Array): Int16Array {
  const out = new Int16Array(input.length);
  for (let i = 0; i < input.length; i++) {
    const x = input[i] as number;
    const clamped = x !== x ? 0 : x < -1 ? -1 : x > 1 ? 1 : x;
    out[i] = Math.floor((clamped < 0 ? clamped * 32768 : clamped * 32767) + 0.5);
  }
  return out;
}

export function pcm16ToFloat(input: Int16Array): Float32Array {
  const out = new Float32Array(input.length);
  for (let i = 0; i < input.length; i++) {
    const s = input[i] as number;
    out[i] = s < 0 ? s / 32768 : s / 32767;
  }
  return out;
}

/** Little-endian on every platform: the bytes are written one by one, not by viewing the array's memory. */
export function pcm16ToBytes(samples: Int16Array): Uint8Array<ArrayBuffer> {
  const out = new Uint8Array(samples.length * BYTES_PER_SAMPLE);
  const view = new DataView(out.buffer);
  for (let i = 0; i < samples.length; i++) view.setInt16(i * BYTES_PER_SAMPLE, samples[i] as number, true);
  return out;
}

/** The samples in these bytes; the half sample that ends an odd-length buffer is dropped. */
export function bytesToPcm16(bytes: Uint8Array): Int16Array {
  const count = Math.floor(bytes.length / BYTES_PER_SAMPLE);
  const out = new Int16Array(count);
  const view = new DataView(bytes.buffer, bytes.byteOffset, count * BYTES_PER_SAMPLE);
  for (let i = 0; i < count; i++) out[i] = view.getInt16(i * BYTES_PER_SAMPLE, true);
  return out;
}

/** The gateway's rule for the tablet's audio frames: a whole number of 10 ms, from 10 ms to one second. */
export function isValidAudioFrameSize(bytes: number): boolean {
  return Number.isInteger(bytes) && bytes > 0 && bytes % FRAME_UNIT_BYTES === 0 && bytes <= MAX_AUDIO_FRAME_BYTES;
}

/** Joins the tutor's audio frames into whole samples, carrying the odd byte of a frame that ends mid-sample. */
export class PcmReassembler {
  #carry: number | null = null;

  get pendingByte(): boolean {
    return this.#carry !== null;
  }

  push(bytes: Uint8Array): Int16Array {
    if (bytes.length === 0) return new Int16Array(0);
    let data = bytes;
    if (this.#carry !== null) {
      data = new Uint8Array(bytes.length + 1);
      data[0] = this.#carry;
      data.set(bytes, 1);
      this.#carry = null;
    }
    const whole = data.length - (data.length % BYTES_PER_SAMPLE);
    if (whole !== data.length) this.#carry = data[data.length - 1] as number;
    return bytesToPcm16(data.subarray(0, whole));
  }

  reset(): void {
    this.#carry = null;
  }
}

/** Cuts samples into frames of a fixed whole number of 10 ms, as little-endian bytes; the rest waits for the next call. */
export class FrameEncoder {
  readonly frameSamples: number;
  readonly #buffer: Int16Array;
  #filled = 0;

  constructor(frameMs = 20) {
    if (!Number.isInteger(frameMs) || frameMs < 10 || frameMs > 1000 || frameMs % 10 !== 0) {
      throw new RangeError('a frame is a whole number of 10 ms, from 10 ms to one second');
    }
    this.frameSamples = (frameMs / 10) * SAMPLES_PER_10_MS;
    this.#buffer = new Int16Array(this.frameSamples);
  }

  get pendingSamples(): number {
    return this.#filled;
  }

  push(samples: Int16Array): Uint8Array<ArrayBuffer>[] {
    const frames: Uint8Array<ArrayBuffer>[] = [];
    let at = 0;
    while (at < samples.length) {
      const take = Math.min(this.frameSamples - this.#filled, samples.length - at);
      this.#buffer.set(samples.subarray(at, at + take), this.#filled);
      this.#filled += take;
      at += take;
      if (this.#filled === this.frameSamples) {
        frames.push(pcm16ToBytes(this.#buffer));
        this.#filled = 0;
      }
    }
    return frames;
  }

  reset(): void {
    this.#filled = 0;
  }
}
