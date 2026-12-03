/**
 * UUIDv7 (RFC 9562), the `connection_id` of the gateway's `hello`. The same scheme as `socratic_ai_tutor.shared.ids`
 * `Uuid7Generator`: 48 bits of Unix time in milliseconds, the version, a 12-bit counter that makes ids strictly increasing
 * within a millisecond (the timestamp moves on by one if it overflows), the variant, and 62 random bits. A new id for
 * every connection, a reconnection's included: `001` derives the resume command's id from it (TUT-D3), so reusing one
 * would make the resume a no-op.
 */

const MAX_MS = 2 ** 48 - 1;
const UUID7 = /^[0-9a-f]{8}-[0-9a-f]{4}-7[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/;

export type RandomBytes = (length: number) => Uint8Array;

const platformRandom: RandomBytes = (length) => crypto.getRandomValues(new Uint8Array(length));

function clock(value: number): number {
  return Number.isFinite(value) && value >= 0 ? Math.min(Math.floor(value), MAX_MS) : 0;
}

export class Uuid7Generator {
  readonly #now: () => number;
  readonly #random: RandomBytes;
  #lastMs = -1;
  #counter = 0;

  constructor(now: () => number = Date.now, random: RandomBytes = platformRandom) {
    this.#now = now;
    this.#random = random;
  }

  next(): string {
    let ms = Math.max(clock(this.#now()), this.#lastMs);
    if (ms === this.#lastMs) {
      this.#counter += 1;
      if (this.#counter > 0xfff) {
        ms = Math.min(ms + 1, MAX_MS);
        this.#counter = 0;
      }
    } else {
      const seed = this.#random(2);
      this.#counter = ((((seed[0] ?? 0) << 8) | (seed[1] ?? 0)) & 0x7ff); // leave room to count up
    }
    this.#lastMs = ms;
    const tail = this.#random(8);
    const bytes = new Uint8Array(16);
    let rest = ms;
    for (let i = 5; i >= 0; i--) {
      bytes[i] = rest % 256;
      rest = Math.floor(rest / 256);
    }
    bytes[6] = 0x70 | (this.#counter >> 8);
    bytes[7] = this.#counter & 0xff;
    bytes[8] = 0x80 | ((tail[0] ?? 0) & 0x3f);
    for (let i = 1; i < 8; i++) bytes[8 + i] = tail[i] ?? 0;
    const hex = Array.from(bytes, (b) => b.toString(16).padStart(2, '0')).join('');
    return `${hex.slice(0, 8)}-${hex.slice(8, 12)}-${hex.slice(12, 16)}-${hex.slice(16, 20)}-${hex.slice(20)}`;
  }
}

export function isUuid7(text: string): boolean {
  return typeof text === 'string' && UUID7.test(text);
}
