import fc from 'fast-check';
import { describe, expect, it } from 'vitest';
import { encodeHello, encodeTalkButton } from '../../src/protocol/encode';
import { fixtures } from '../support/fixtures';

describe('the tablet’s messages against the text that the Python decoder accepts', () => {
  for (const frame of fixtures.tablet_to_gateway) {
    it(`encodes ${frame.name} as the fixture says`, () => {
      if (frame.kind === 'hello') {
        expect(encodeHello(frame.session_token!, frame.connection_id!)).toEqual({ ok: true, text: frame.text });
      } else {
        expect(encodeTalkButton(frame.down!)).toBe(frame.text);
      }
    });
  }
  for (const refusal of fixtures.tablet_hello_refusals) {
    it(`refuses ${refusal.name}, which the gateway would answer by closing the connection`, () => {
      const token = refusal.session_token_char.repeat(refusal.session_token_chars);
      expect(encodeHello(token, refusal.connection_id).ok).toBe(false);
    });
  }
});

describe('encodeHello', () => {
  const token = fc.string({ unit: 'binary', minLength: 1, maxLength: 200 });
  const id = fc.stringMatching(/^[A-Za-z0-9_.:-]{1,100}$/);

  it('writes the first frame of a connection: a JSON object whose fields are the token and the id', () => {
    fc.assert(
      fc.property(token, id, (secret, connectionId) => {
        const result = encodeHello(secret, connectionId);
        expect(result.ok).toBe(true);
        if (result.ok) {
          expect(JSON.parse(result.text)).toEqual({ type: 'hello', session_token: secret, connection_id: connectionId });
          expect(result.text.startsWith('{"type":"hello","session_token":')).toBe(true);
          expect(result.text.length).toBeLessThanOrEqual(65_536);
        }
      }),
    );
  });
  it('refuses what the gateway would refuse and says why without quoting it', () => {
    expect(encodeHello('', 'c-1')).toEqual({ ok: false, error: 'invalid_token' });
    expect(encodeHello('t'.repeat(2049), 'c-1')).toEqual({ ok: false, error: 'invalid_token' });
    expect(encodeHello('t', '')).toEqual({ ok: false, error: 'invalid_connection_id' });
    expect(encodeHello('t', 'a b')).toEqual({ ok: false, error: 'invalid_connection_id' });
    expect(encodeHello('t', 'c'.repeat(101))).toEqual({ ok: false, error: 'invalid_connection_id' });
    expect(encodeHello('t', 'c'.repeat(100)).ok).toBe(true);
    expect(encodeHello('t'.repeat(2048), 'c-1').ok).toBe(true);
    expect(encodeHello(5 as unknown as string, 'c-1')).toEqual({ ok: false, error: 'invalid_token' });
    expect(encodeHello('t', null as unknown as string)).toEqual({ ok: false, error: 'invalid_connection_id' });
  });
  it('never puts the token in an error', () => {
    const result = encodeHello('secret-token-that-is-fine', 'bad id');
    expect(JSON.stringify(result)).not.toContain('secret-token');
  });
  it('is total', () => {
    fc.assert(
      fc.property(fc.anything(), fc.anything(), (a, b) => {
        const result = encodeHello(a as string, b as string);
        expect(typeof result.ok).toBe('boolean');
      }),
    );
  });
});

describe('encodeTalkButton', () => {
  it('says down or up and nothing else', () => {
    expect(JSON.parse(encodeTalkButton(true))).toEqual({ type: 'talk_button', state: 'down' });
    expect(JSON.parse(encodeTalkButton(false))).toEqual({ type: 'talk_button', state: 'up' });
  });
});
