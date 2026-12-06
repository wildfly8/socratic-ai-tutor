import fc from 'fast-check';
import { describe, expect, it } from 'vitest';
import { characterCount, encodeHello, encodeStop, encodeTalkButton, encodeText, isWellFormed, textError } from '../../src/protocol/encode';
import { MAX_TEXT_CHARS } from '../../src/protocol/limits';
import { fixtures } from '../support/fixtures';

describe('the client’s messages against the text that the Python decoder accepts', () => {
  for (const frame of fixtures.tablet_to_gateway) {
    it(`encodes ${frame.name} as the fixture says`, () => {
      if (frame.kind === 'hello') {
        expect(encodeHello(frame.session_token!, frame.connection_id!)).toEqual({ ok: true, text: frame.text });
      } else if (frame.kind === 'talk_button') {
        expect(encodeTalkButton(frame.down!)).toBe(frame.text);
      } else if (frame.kind === 'text') {
        expect(encodeText(frame.value!, frame.pasted!)).toEqual({ ok: true, text: frame.text });
      } else {
        expect(encodeStop()).toBe(frame.text);
      }
    });
  }
  for (const refusal of fixtures.tablet_hello_refusals) {
    it(`refuses ${refusal.name}, which the gateway would answer by closing the connection`, () => {
      const token = refusal.session_token_char.repeat(refusal.session_token_chars);
      expect(encodeHello(token, refusal.connection_id).ok).toBe(false);
    });
  }
  for (const refusal of fixtures.tablet_text_refusals) {
    it(`refuses ${refusal.name}, which the gateway would answer by closing the connection`, () => {
      expect(encodeText(refusal.value, refusal.pasted).ok).toBe(false);
      expect(textError(refusal.value)).not.toBeNull();
    });
  }
  it('has a refusal of each kind, so that the loop above is not vacuous', () => {
    const kinds = new Set(fixtures.tablet_text_refusals.map((refusal) => textError(refusal.value)));
    expect([...kinds].sort()).toEqual(['blank_text', 'invalid_text', 'text_too_long']);
    expect(fixtures.constants.max_text_chars).toBe(MAX_TEXT_CHARS);
  });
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

/** The platform's own judgement of whether a string can be written as UTF-8: `encodeURIComponent` throws on a lone surrogate. */
function wellFormedByTheBrowser(text: string): boolean {
  try {
    encodeURIComponent(text);
    return true;
  } catch {
    return false;
  }
}

describe('encodeText: a typed message goes out only as the gateway accepts it', () => {
  const words = fc.string({ unit: 'grapheme', minLength: 1, maxLength: 300 }).filter((text) => textError(text) === null);

  it('writes one JSON object with the text, whole, and whether any of it was pasted', () => {
    fc.assert(
      fc.property(words, fc.boolean(), (text, pasted) => {
        const result = encodeText(text, pasted);
        expect(result.ok).toBe(true);
        if (result.ok) expect(JSON.parse(result.text)).toEqual({ type: 'text', text, pasted });
      }),
    );
  });
  it('keeps the words as they were typed: no trimming, no changing of spaces or line breaks', () => {
    const text = '  first line\n\tsecond line  ';
    const result = encodeText(text, false);
    expect(result.ok && (JSON.parse(result.text) as { text: string }).text).toBe(text);
  });
  it('refuses white space by the gateway’s rule: JavaScript’s, and the controls that Python also removes', () => {
    for (const blank of ['', ' ', '\n', '\t \n', ' ', ' ', '　', ' ', '﻿', '\u001c', '\u001d', '\u001e', '\u001f', '\u0085']) {
      expect(textError(blank), JSON.stringify(blank)).toBe('blank_text');
    }
    expect(textError('a')).toBeNull();
    expect(textError('​')).toBeNull(); // a zero-width space is not white space to either side
  });
  it('counts characters, not UTF-16 units: an emoji is one', () => {
    expect(characterCount('\u{1F600}')).toBe(1);
    expect(characterCount('a\u{1F600}b')).toBe(3);
    expect(characterCount('é')).toBe(1);
    expect(textError('\u{1F600}'.repeat(MAX_TEXT_CHARS))).toBeNull();
    expect(textError('\u{1F600}'.repeat(MAX_TEXT_CHARS + 1))).toBe('text_too_long');
    expect(textError('x'.repeat(MAX_TEXT_CHARS))).toBeNull();
    expect(textError('x'.repeat(MAX_TEXT_CHARS + 1))).toBe('text_too_long');
  });
  it('refuses a lone surrogate, which could not be written as UTF-8, and accepts a whole pair', () => {
    expect(isWellFormed('a\u{1F600}b')).toBe(true);
    expect(isWellFormed('a\ud800b')).toBe(false);
    expect(isWellFormed('\udc00')).toBe(false);
    expect(isWellFormed('\ud83d')).toBe(false); // a high half at the end
    expect(isWellFormed('\ude00\ud83d')).toBe(false); // the halves the wrong way round
    expect(textError('a\ud800b')).toBe('invalid_text');
    fc.assert(
      fc.property(fc.string({ unit: 'binary', maxLength: 100 }), (text) => {
        expect(isWellFormed(text)).toBe(wellFormedByTheBrowser(text));
      }),
    );
  });
  it('refuses first what is blank, then what is too long, then what is malformed', () => {
    expect(textError(' '.repeat(MAX_TEXT_CHARS * 3))).toBe('blank_text');
    expect(textError('\ud800'.repeat(MAX_TEXT_CHARS + 1))).toBe('text_too_long');
  });
  it('says why in one of three fixed codes and never quotes the words', () => {
    const secret = 'synthetic-private-words-4711';
    for (const text of ['', ' ', secret.repeat(100), `${secret}\ud800`]) {
      const result = encodeText(text, false);
      expect(JSON.stringify(result)).not.toContain(secret);
      if (!result.ok) expect(['blank_text', 'text_too_long', 'invalid_text']).toContain(result.error);
    }
  });
  it('is total: whatever it is given, it answers', () => {
    fc.assert(
      fc.property(fc.anything(), fc.anything(), (text, pasted) => {
        const result = encodeText(text as string, pasted as boolean);
        expect(typeof result.ok).toBe('boolean');
        expect(textError(text) === null).toBe(result.ok);
      }),
    );
  });
  it('writes a text frame that is within the frame bound for any text the gateway accepts', () => {
    const result = encodeText('\u0001'.repeat(MAX_TEXT_CHARS), true); // the longest escape: six characters for one
    expect(result.ok && result.text.length).toBeLessThanOrEqual(65_536);
  });
});

describe('encodeStop', () => {
  it('is one object with a type and nothing else', () => {
    expect(JSON.parse(encodeStop())).toEqual({ type: 'stop' });
  });
});
