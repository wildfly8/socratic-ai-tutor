import fc from 'fast-check';
import { describe, expect, it } from 'vitest';
import { DECODE_ERRORS, decodeFrame, decodeGatewayText, hasRepeatedKey } from '../../src/protocol/decode';
import type { GatewayMessage } from '../../src/protocol/messages';
import { fixtures, textOf, type FixtureFrame } from '../support/fixtures';

/** The fixtures name wire fields (snake_case); the screen's messages name them in camelCase. */
function typed(message: NonNullable<FixtureFrame['message']>): GatewayMessage {
  if (message.type === 'state') return { type: 'state', state: message.state as 'listening' | 'thinking' | 'speaking' };
  if (message.type === 'closed') return { type: 'closed', reason: message.reason as 'fenced' | 'ended' | 'error' };
  return {
    type: 'caption',
    speaker: message.speaker as 'tutor' | 'learner',
    id: message.id as string,
    text: message.text as string,
    modality: (message.modality ?? null) as 'voice' | 'typed' | null,
  };
}

describe('decodeGatewayText against the fixtures that the Python codecs generate', () => {
  for (const frame of fixtures.gateway_to_tablet.valid) {
    it(`accepts ${frame.name}`, () => {
      expect(decodeGatewayText(textOf(frame))).toEqual({ ok: true, message: typed(frame.message!) });
    });
  }
  for (const frame of fixtures.gateway_to_tablet.invalid) {
    it(`refuses ${frame.name} as ${frame.error}`, () => {
      expect(decodeGatewayText(textOf(frame))).toEqual({ ok: false, error: frame.error });
    });
  }
});

describe('decodeGatewayText is total', () => {
  const noThrow = (input: unknown): void => {
    const result = decodeGatewayText(input);
    expect(typeof result.ok).toBe('boolean');
    if (!result.ok) expect(DECODE_ERRORS).toContain(result.error);
  };

  it('answers every string', () => {
    fc.assert(fc.property(fc.string({ unit: 'binary', maxLength: 300 }), (text) => noThrow(text)));
  });
  it('answers every JSON text', () => {
    fc.assert(fc.property(fc.json(), (text) => noThrow(text)));
  });
  it('answers every JSON value that has been through a mutation', () => {
    const mutated = fc
      .tuple(fc.json(), fc.nat(40), fc.string({ unit: 'binary', maxLength: 4 }))
      .map(([text, at, junk]) => text.slice(0, at) + junk + text.slice(at + 1));
    fc.assert(fc.property(mutated, (text) => noThrow(text)));
  });
  it('answers every value that is not text with not_text', () => {
    fc.assert(
      fc.property(
        fc.anything().filter((value) => typeof value !== 'string'),
        (value) => {
          expect(decodeGatewayText(value)).toEqual({ ok: false, error: 'not_text' });
        },
      ),
    );
  });
  it('answers hostile values without throwing', () => {
    const hostile = { toString: () => { throw new Error('boom'); }, valueOf: () => { throw new Error('boom'); } };
    for (const value of [undefined, null, NaN, 0, -0, 1n, Symbol('x'), () => 1, hostile, new Proxy({}, { get: () => { throw new Error('boom'); } })]) {
      expect(decodeGatewayText(value)).toEqual({ ok: false, error: 'not_text' });
    }
  });
  it('accepts a message that survives being embedded in noise only when it is exactly one message', () => {
    fc.assert(
      fc.property(fc.constantFrom('listening', 'thinking', 'speaking'), fc.string({ maxLength: 20 }), (state, noise) => {
        const exact = JSON.stringify({ type: 'state', state });
        expect(decodeGatewayText(exact)).toEqual({ ok: true, message: { type: 'state', state } });
        if (noise.trim() !== '') expect(decodeGatewayText(exact + noise).ok).toBe(false);
      }),
    );
  });
  it('accepts every valid state however the object is padded with other fields', () => {
    const extras = fc.dictionary(fc.string({ minLength: 1, maxLength: 8 }).filter((key) => !['type', 'state', 'reason', 'speaker', 'id', 'text', 'modality'].includes(key)), fc.jsonValue(), { maxKeys: 4 });
    fc.assert(
      fc.property(extras, fc.constantFrom('listening', 'thinking', 'speaking'), (extra, state) => {
        const text = JSON.stringify({ ...extra, type: 'state', state });
        expect(decodeGatewayText(text)).toEqual({ ok: true, message: { type: 'state', state } });
      }),
    );
  });
  it('accepts a caption id exactly when it is one to a hundred of letters, digits, dot, underscore, colon and hyphen', () => {
    fc.assert(
      fc.property(fc.string({ unit: 'binary', maxLength: 110 }), (id) => {
        const valid = /^[A-Za-z0-9_.:-]{1,100}$/.test(id);
        const result = decodeGatewayText(JSON.stringify({ type: 'caption', speaker: 'tutor', id, text: 'x' }));
        expect(result.ok).toBe(valid);
      }),
    );
  });
  it('accepts a caption text exactly when it is one to 2000 characters, counting an emoji once', () => {
    fc.assert(
      fc.property(fc.integer({ min: 0, max: 2100 }), fc.constantFrom('x', '\u{1F600}', '\u00e9'), (count, unit) => {
        const text = unit.repeat(count);
        const result = decodeGatewayText(JSON.stringify({ type: 'caption', speaker: 'learner', id: 'u-1', text, modality: 'voice' }));
        expect(result.ok).toBe(count >= 1 && count <= fixtures.constants.max_text_chars);
      }),
    );
  });
  it('gives a learner’s caption a modality of voice or typed and a tutor’s none at all', () => {
    const decode = (fields: object) => decodeGatewayText(JSON.stringify({ type: 'caption', id: 'c-1', text: 'Hello.', ...fields })).ok;
    for (const modality of ['voice', 'typed']) {
      expect(decode({ speaker: 'learner', modality })).toBe(true);
      expect(decode({ speaker: 'tutor', modality })).toBe(false);
    }
    for (const modality of [undefined, null, 'control', 'Voice', '', 1, true, ['voice']]) expect(decode({ speaker: 'learner', modality })).toBe(false);
    expect(decode({ speaker: 'tutor' })).toBe(true);
    expect(decode({ speaker: 'tutor', modality: null })).toBe(false);
  });
  it('refuses a message of the earlier design: the display of a picture and the languages heard', () => {
    expect(decodeGatewayText('{"type":"display","picture_asset_id":"apple-1"}')).toEqual({ ok: false, error: 'unknown_type' });
    expect(decodeGatewayText('{"type":"languages_detected","languages":["ko"]}')).toEqual({ ok: false, error: 'unknown_type' });
  });
});

describe('what an error says', () => {
  it('is one of a few fixed codes and never quotes the frame (a frame may hold a token or a learner’s words)', () => {
    const secret = 'synthetic-secret-token-4711';
    const frames = [
      `{"type":"state","state":"${secret}"}`,
      `{"type":"${secret}"}`,
      `{"type":"closed","reason":"${secret}"}`,
      `{"type":"caption","speaker":"${secret}","id":"c-1","text":"x"}`,
      `{"type":"caption","speaker":"learner","id":"${secret} ","text":"x","modality":"typed"}`,
      `{"type":"caption","speaker":"learner","id":"c-1","text":"x","modality":"${secret}"}`,
      `${secret}`,
      `["${secret}"]`,
      `{"${secret}":1,"${secret}":2}`,
    ];
    for (const frame of frames) {
      const result = decodeGatewayText(frame);
      expect(result.ok).toBe(false);
      expect(JSON.stringify(result)).not.toContain(secret);
      expect(Object.keys(result).sort()).toEqual(['error', 'ok']);
    }
  });
  it('is a closed set', () => {
    expect([...DECODE_ERRORS].sort()).toEqual(
      ['invalid_field', 'no_type', 'not_json', 'not_object', 'not_text', 'repeated_field', 'too_large', 'unknown_type'].sort(),
    );
  });
});

describe('hasRepeatedKey', () => {
  it('sees a repeat at any depth and after any escape', () => {
    expect(hasRepeatedKey('{"a":1,"a":2}')).toBe(true);
    expect(hasRepeatedKey('{"a":{"b":1,"b":2}}')).toBe(true);
    expect(hasRepeatedKey('[{"a":1},{"a":2}]')).toBe(false);
    expect(hasRepeatedKey('{"a":[{"b":1,"b":2}]}')).toBe(true);
    expect(hasRepeatedKey('{"a":1,"\\u0061":2}')).toBe(true);
    expect(hasRepeatedKey('{"a":"a","b":"a"}')).toBe(false);
    expect(hasRepeatedKey('{"a":{"a":1}}')).toBe(false);
    expect(hasRepeatedKey('{"a\\"":1,"a\\\\":2}')).toBe(false);
    expect(hasRepeatedKey('{"a,":1,"a":2}')).toBe(false);
    expect(hasRepeatedKey('{}')).toBe(false);
    expect(hasRepeatedKey('[]')).toBe(false);
    expect(hasRepeatedKey('"x"')).toBe(false);
  });
  it('finds no repeat in an object that has none, and one in the same object with a pair written twice', () => {
    const value = fc.dictionary(fc.string({ unit: 'binary', minLength: 1, maxLength: 6 }), fc.jsonValue({ maxDepth: 2 }), { minKeys: 1, maxKeys: 6 });
    fc.assert(
      fc.property(value, fc.nat(), (object, pick) => {
        const text = JSON.stringify(object);
        expect(hasRepeatedKey(text)).toBe(false);
        const keys = Object.keys(object);
        const key = keys[pick % keys.length]!;
        const pair = `${JSON.stringify(key)}:${JSON.stringify(object[key])}`;
        expect(hasRepeatedKey(`{${pair},${text.slice(1)}`)).toBe(true);
      }),
    );
  });
  it('does not throw on text that is not JSON', () => {
    fc.assert(fc.property(fc.string({ unit: 'binary', maxLength: 200 }), (text) => typeof hasRepeatedKey(text) === 'boolean'));
  });
});

describe('decodeFrame', () => {
  it('reads a text frame as a message and a binary frame as audio', () => {
    expect(decodeFrame('{"type":"state","state":"speaking"}')).toEqual({ kind: 'message', message: { type: 'state', state: 'speaking' } });
    const bytes = new Uint8Array([1, 0, 2, 0]);
    const frame = decodeFrame(bytes.buffer);
    expect(frame.kind).toBe('audio');
    if (frame.kind === 'audio') expect([...frame.bytes]).toEqual([1, 0, 2, 0]);
  });
  it('reads a view of a larger buffer by its own bytes', () => {
    const whole = new Uint8Array([9, 9, 1, 2, 3, 9]);
    const frame = decodeFrame(whole.subarray(2, 5));
    expect(frame.kind === 'audio' && [...frame.bytes]).toEqual([1, 2, 3]);
  });
  it('reports a text frame that is not a message', () => {
    expect(decodeFrame('nope')).toEqual({ kind: 'invalid', error: 'not_json' });
    expect(decodeFrame('{"type":"hello"}')).toEqual({ kind: 'invalid', error: 'unknown_type' });
  });
  it('is total: anything else is an unsupported frame', () => {
    fc.assert(
      fc.property(
        fc.anything().filter((value) => typeof value !== 'string' && !(value instanceof ArrayBuffer) && !ArrayBuffer.isView(value)),
        (value) => {
          expect(decodeFrame(value)).toEqual({ kind: 'invalid', error: 'unsupported_frame' });
        },
      ),
    );
    expect(decodeFrame(new Blob([new Uint8Array([1])]))).toEqual({ kind: 'invalid', error: 'unsupported_frame' });
    expect(decodeFrame(null)).toEqual({ kind: 'invalid', error: 'unsupported_frame' });
  });
  it('returns the bytes of any binary frame untouched', () => {
    fc.assert(
      fc.property(fc.uint8Array({ maxLength: 500 }), (bytes) => {
        const copy = bytes.slice();
        const frame = decodeFrame(copy.buffer);
        expect(frame.kind === 'audio' && [...frame.bytes]).toEqual([...bytes]);
      }),
    );
  });
});
