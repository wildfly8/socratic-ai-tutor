/**
 * Total decoders for what the gateway sends the tablet (contracts/voice-protocol.md). A decoder never throws, whatever it
 * is given, and its failure is one of a few fixed codes that never quote the input: a frame may hold a bearer token or a
 * child's words. The structural rules are those of the gateway's own codec (`protocol.py` `_parse`): at most 64 KiB,
 * one JSON object, a string `type`, no field repeated at any depth; fields the contract does not name are ignored.
 */

import { MAX_FRAME_CHARS } from './limits';
import type { CloseReason, GatewayMessage, GatewayState } from './messages';

export const DECODE_ERRORS = [
  'not_text',
  'too_large',
  'not_json',
  'not_object',
  'no_type',
  'unknown_type',
  'invalid_field',
  'repeated_field',
] as const;
export type DecodeError = (typeof DECODE_ERRORS)[number];

export type Decoded =
  | { readonly ok: true; readonly message: GatewayMessage }
  | { readonly ok: false; readonly error: DecodeError };

export type Frame =
  | { readonly kind: 'message'; readonly message: GatewayMessage }
  | { readonly kind: 'audio'; readonly bytes: Uint8Array }
  | { readonly kind: 'invalid'; readonly error: DecodeError | 'unsupported_frame' };

const STATES: ReadonlySet<string> = new Set<GatewayState>(['listening', 'thinking', 'speaking']);
const REASONS: ReadonlySet<string> = new Set<CloseReason>(['fenced', 'ended', 'error']);
const ASSET_ID = /^[A-Za-z0-9_.-]{1,100}$/;

const fail = (error: DecodeError): Decoded => ({ ok: false, error });
const has = (object: object, key: string): boolean => Object.prototype.hasOwnProperty.call(object, key);

export function decodeGatewayText(raw: unknown): Decoded {
  try {
    return decodeText(raw);
  } catch {
    return fail('not_json'); // unreachable by construction; the decoder is total even if the platform surprises it
  }
}

function decodeText(raw: unknown): Decoded {
  if (typeof raw !== 'string') return fail('not_text');
  if (raw.length > MAX_FRAME_CHARS) return fail('too_large');
  let value: unknown;
  try {
    value = JSON.parse(raw);
  } catch {
    return fail('not_json');
  }
  if (hasRepeatedKey(raw)) return fail('repeated_field');
  if (typeof value !== 'object' || value === null || Array.isArray(value)) return fail('not_object');
  const body = value as Record<string, unknown>;
  const kind = has(body, 'type') ? body['type'] : undefined;
  if (typeof kind !== 'string') return fail('no_type');
  switch (kind) {
    case 'state': {
      const state = has(body, 'state') ? body['state'] : undefined;
      return typeof state === 'string' && STATES.has(state)
        ? { ok: true, message: { type: 'state', state: state as GatewayState } }
        : fail('invalid_field');
    }
    case 'closed': {
      const reason = has(body, 'reason') ? body['reason'] : undefined;
      return typeof reason === 'string' && REASONS.has(reason)
        ? { ok: true, message: { type: 'closed', reason: reason as CloseReason } }
        : fail('invalid_field');
    }
    case 'display': {
      if (!has(body, 'picture_asset_id')) return fail('invalid_field'); // an absent field is a defect, not "clear"
      const asset = body['picture_asset_id'];
      if (asset === null) return { ok: true, message: { type: 'display', pictureAssetId: null } };
      return typeof asset === 'string' && ASSET_ID.test(asset)
        ? { ok: true, message: { type: 'display', pictureAssetId: asset } }
        : fail('invalid_field');
    }
    default:
      return fail('unknown_type');
  }
}

/** One WebSocket message: a string is a control message, a binary frame is the tutor's audio. */
export function decodeFrame(data: unknown): Frame {
  if (typeof data === 'string') {
    const decoded = decodeGatewayText(data);
    return decoded.ok ? { kind: 'message', message: decoded.message } : { kind: 'invalid', error: decoded.error };
  }
  const tag = Object.prototype.toString.call(data);
  if (tag === '[object ArrayBuffer]') return { kind: 'audio', bytes: new Uint8Array(data as ArrayBuffer) };
  if (ArrayBuffer.isView(data)) {
    return { kind: 'audio', bytes: new Uint8Array(data.buffer as ArrayBuffer, data.byteOffset, data.byteLength) };
  }
  return { kind: 'invalid', error: 'unsupported_frame' };
}

/**
 * Whether valid JSON text repeats a field name in any object, at any depth, after unescaping (the gateway's decoder
 * refuses such a frame; `JSON.parse` would silently keep the last value). Total: text that is not JSON gives false.
 */
export function hasRepeatedKey(text: string): boolean {
  const stack: Array<Set<string> | null> = []; // a Set for an object, null for an array
  let expectKey = false;
  let i = 0;
  const n = text.length;
  while (i < n) {
    const c = text[i];
    if (c === '"') {
      let j = i + 1;
      while (j < n && text[j] !== '"') j += text[j] === '\\' ? 2 : 1;
      const top = stack[stack.length - 1];
      if (top instanceof Set && expectKey) {
        const literal = text.slice(i, j + 1);
        let key = literal;
        try {
          key = JSON.parse(literal) as string;
        } catch {
          /* not JSON: compare the raw literal */
        }
        if (top.has(key)) return true;
        top.add(key);
        expectKey = false;
      }
      i = j + 1;
      continue;
    }
    if (c === '{') {
      stack.push(new Set());
      expectKey = true;
    } else if (c === '[') {
      stack.push(null);
      expectKey = false;
    } else if (c === '}' || c === ']') {
      stack.pop();
      expectKey = false;
    } else if (c === ',') {
      expectKey = stack[stack.length - 1] instanceof Set;
    }
    i++;
  }
  return false;
}
