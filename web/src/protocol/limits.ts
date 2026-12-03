/**
 * The numbers of specs/006-voice/contracts/voice-protocol.md as the gateway enforces them
 * (src/socratic_ai_tutor/voice/application/protocol.py and gateway.py). The talk screen never sends more than these allow:
 * the gateway answers a frame outside them by closing the connection with reason `error`.
 */

export const SAMPLE_RATE = 16_000; // audio is 16 kHz mono PCM16 little-endian in both directions
export const BYTES_PER_SAMPLE = 2;
export const BYTES_PER_MS = (SAMPLE_RATE * BYTES_PER_SAMPLE) / 1000; // 32
export const SAMPLES_PER_10_MS = SAMPLE_RATE / 100; // 160

/** The tablet's audio frames are a whole number of 10 ms: 320 bytes, up to one second. */
export const FRAME_UNIT_BYTES = 10 * BYTES_PER_MS;
export const MAX_AUDIO_FRAME_BYTES = 1000 * BYTES_PER_MS;

export const MAX_FRAME_CHARS = 65_536; // a text frame holds one object of at most 64 KiB
export const MAX_TOKEN_CHARS = 2048; // the session token in `hello`
export const MAX_ID_CHARS = 100; // connection ids, asset ids

export const GATEWAY_PATH = '/voice';

/** Where the picture card's images are fetched from, on the page's own origin (the protocol names an asset id, not an address). */
export const PICTURE_PATH = '/pictures/';
