import fc from 'fast-check';
import { describe, expect, it } from 'vitest';
import {
  DecodeError,
  bool,
  decodeAcknowledged,
  decodeChallenge,
  decodeChild,
  decodeChildren,
  decodeClassLimitSet,
  decodeConsentDone,
  decodeConsentView,
  decodeCsrf,
  decodeDeletionRequested,
  decodeLessonStarted,
  decodeLessonStopped,
  decodeLimitSet,
  decodeMe,
  decodeProgress,
  decodeSignInOptions,
  decodeTexts,
  dictionary,
  int,
  list,
  nullable,
  oneOf,
  record,
  str,
  type Decoder,
} from '../../../src/portal/api/decode';
import { challenge, child, consentView, me, progress, texts } from '../support/data';

const decodes = <T>(decoder: Decoder<T>, value: unknown): boolean => {
  try {
    decoder(value, 'x');
    return true;
  } catch (error) {
    expect(error).toBeInstanceOf(DecodeError); // the only way a decoder fails
    return false;
  }
};

describe('the building blocks', () => {
  it('accept their own kind and refuse the others', () => {
    expect(decodes(str, 'a')).toBe(true);
    expect(decodes(str, 1)).toBe(false);
    expect(decodes(bool, false)).toBe(true);
    expect(decodes(bool, 0)).toBe(false);
    expect(decodes(int, 3)).toBe(true);
    for (const bad of [1.5, Number.NaN, Number.POSITIVE_INFINITY, 2 ** 60, '3', null, true]) expect(decodes(int, bad), String(bad)).toBe(false);
  });
  it('nullable lets null through and decodes the rest', () => {
    expect(nullable(str)(null, 'x')).toBeNull();
    expect(nullable(str)('a', 'x')).toBe('a');
    expect(decodes(nullable(str), 5)).toBe(false);
    expect(decodes(nullable(str), undefined)).toBe(false);
  });
  it('list decodes every item and names the one that failed', () => {
    expect(list(int)([1, 2], 'x')).toEqual([1, 2]);
    expect(() => list(int)([1, 'two'], 'xs')).toThrow(expect.objectContaining({ place: 'xs[1]' }));
    expect(decodes(list(int), {})).toBe(false);
    expect(decodes(list(int), 'abc')).toBe(false);
  });
  it('oneOf takes only the words it was given', () => {
    const colour = oneOf('red', 'blue');
    expect(colour('red', 'x')).toBe('red');
    for (const bad of ['green', 'RED', '', 1, null, ['red']]) expect(decodes(colour, bad), String(bad)).toBe(false);
  });
  it('record needs every key of its shape, takes more, and refuses what is not an object', () => {
    const shape = record<{ a: string; b: number }>({ a: str, b: int });
    expect(shape({ a: 'x', b: 1, c: 'more' }, 'r')).toEqual({ a: 'x', b: 1 });
    for (const bad of [{ a: 'x' }, { b: 1 }, {}, null, [], 'a', 5, { a: 'x', b: '1' }]) expect(decodes(shape, bad), JSON.stringify(bad)).toBe(false);
  });
  it('record does not read what the prototype has, whatever the name', () => {
    expect(decodes(record<{ toString: string }>({ toString: str }), {})).toBe(false);
    const inherited = record<{ ['__proto__']: object }>({ ['__proto__']: record<object>({}) }); // `{}` has a prototype, which is an object: only an own key may count
    expect(decodes(inherited, {})).toBe(false);
    expect(decodes(inherited, JSON.parse('{"__proto__": {}}'))).toBe(true); // an own key of that name, as JSON can make, does
  });
  it('record is not an array, even for a shape that asks for nothing', () => {
    expect(decodes(record<object>({}), [])).toBe(false);
    expect(decodes(record<object>({}), {})).toBe(true);
  });
  it('dictionary decodes every value under any name', () => {
    expect(dictionary(int)({ a: 1, b: 2 }, 'd')).toEqual({ a: 1, b: 2 });
    expect(decodes(dictionary(int), { a: 'x' })).toBe(false);
    expect(decodes(dictionary(int), [])).toBe(false);
    expect(decodes(dictionary(int), null)).toBe(false);
  });
});

describe('what the server answers', () => {
  it('is a sign-in screen, an account, children, a consent view, texts and a report, as the server writes them', () => {
    expect(decodeSignInOptions({ kind: 'development', choices: ['alpha'] }, 'a')).toEqual({ kind: 'development', choices: ['alpha'] });
    expect(decodeMe(me(), 'a')).toEqual(me());
    expect(decodeChild(child('c1'), 'a')).toEqual(child('c1'));
    expect(decodeChildren({ children: [child('c1'), child('c2')] }, 'a')).toEqual([child('c1'), child('c2')]);
    expect(decodeChildren({ children: [] }, 'a')).toEqual([]);
    expect(decodeConsentView(consentView('granted'), 'a')).toEqual(consentView('granted'));
    expect(decodeTexts(texts(), 'a')).toEqual(texts());
    expect(decodeProgress(progress(), 'a')).toEqual(progress());
  });
  it('is a child with no profile once deletion was asked for', () => {
    const deleted = child('c1', { profile: null, consent: { status: 'deleted', scopes: [], reconsent_needed: false } });
    expect(decodeChild(deleted, 'a')).toEqual(deleted);
  });
  it('is a progress report whose text may be none', () => {
    expect(decodeProgress(progress({ text: null }), 'a').text).toBeNull();
    expect(decodes(decodeProgress, { ...progress(), language: 'fr' })).toBe(false);
  });
  it('is only the four consent states', () => {
    for (const status of ['none', 'granted', 'revoked', 'deleted']) expect(decodes(decodeChild, { ...child(), consent: { status, scopes: [], reconsent_needed: false } })).toBe(true);
    for (const status of ['pending', 'GRANTED', '', null]) expect(decodes(decodeChild, { ...child(), consent: { status, scopes: [], reconsent_needed: false } }), String(status)).toBe(false);
  });
  it('unwraps the small answers of the changes', () => {
    expect(decodeConsentDone({ consent: { status: 'granted', scopes: ['core'], reconsent_needed: false } }, 'a')).toEqual({ status: 'granted', scopes: ['core'], reconsent_needed: false });
    expect(decodeLimitSet({ limit: { minutes: 15, applies_from: '2027-01-19' } }, 'a')).toEqual({ minutes: 15, applies_from: '2027-01-19' });
    expect(decodeLessonStarted({ lesson: { running: true, budget_minutes: 12 } }, 'a')).toEqual({ running: true, budget_minutes: 12 });
    expect(decodeLessonStopped({ lesson: { running: false } }, 'a')).toEqual({ running: false });
    expect(decodeAcknowledged({ safety: { pending_count: 1 } }, 'a')).toEqual({ pending_count: 1 });
    expect(decodeChallenge({ deletion: challenge() }, 'a')).toEqual(challenge());
    expect(decodeDeletionRequested({ deletion: { state: 'requested', purge_within_days: 7 } }, 'a')).toEqual({ state: 'requested', purge_within_days: 7 });
    expect(decodeCsrf({ csrf_token: 't' }, 'a')).toEqual({ csrf_token: 't' });
  });
  it('refuses an answer that lacks what the screens need, one key at a time', () => {
    const whole = child('c1') as unknown as Record<string, unknown>;
    for (const key of Object.keys(whole)) {
      const { [key]: _gone, ...rest } = whole;
      expect(decodes(decodeChild, rest), key).toBe(false);
    }
    const account = me() as unknown as Record<string, unknown>;
    for (const key of Object.keys(account)) {
      const { [key]: _gone, ...rest } = account;
      expect(decodes(decodeMe, rest), key).toBe(false);
    }
    expect(decodes(decodeMe, { ...account, options: { ...me().options, purge_days: '7' } })).toBe(false);
  });
});

describe('a decoder is total', () => {
  const everyDecoder: [string, Decoder<unknown>][] = [
    ['child', decodeChild],
    ['children', decodeChildren],
    ['me', decodeMe],
    ['consent', decodeConsentView],
    ['texts', decodeTexts],
    ['progress', decodeProgress],
    ['options', decodeSignInOptions],
    ['challenge', decodeChallenge],
    ['limit', decodeLimitSet],
  ];
  it('gives a value or a DecodeError for any JSON', () => {
    fc.assert(
      fc.property(fc.jsonValue(), (value) => {
        for (const [, decoder] of everyDecoder) decodes(decoder, value);
      }),
    );
  });
  it('gives one for values that JSON cannot hold either', () => {
    for (const value of [undefined, () => 1, Symbol('s'), 10n, new Date(0), new Map(), Object.create(null)]) {
      for (const [, decoder] of everyDecoder) decodes(decoder, value);
    }
  });
  it('decodes what was made valid, to the same value', () => {
    const word = fc.record({ word: fc.string(), day: fc.string() });
    const valid = fc.record({
      language: fc.constantFrom('ko', 'en'),
      cut_off: fc.integer({ min: 0, max: 1000 }),
      met: fc.array(word, { maxLength: 4 }),
      recalled: fc.array(word, { maxLength: 4 }),
      mastered: fc.array(fc.string(), { maxLength: 4 }),
      lessons_completed: fc.integer({ min: 0, max: 100 }),
      active_minutes: fc.integer({ min: 0, max: 10000 }),
      complete: fc.boolean(),
      text: fc.option(fc.string(), { nil: null }),
    });
    fc.assert(
      fc.property(valid, (value) => {
        expect(decodeProgress(value, 'p')).toEqual(value);
      }),
    );
  });
  it('names a place in a failure and never quotes what it was given', () => {
    const canary = 'Qx7-canary-nickname';
    for (const bad of [{ child_id: canary, profile: canary }, { child_id: 5, profile: { nickname: canary } }, canary, [canary], { children: [{ child_id: canary }] }]) {
      for (const decoder of [decodeChild, decodeChildren]) {
        try {
          decoder(bad, 'answer');
        } catch (error) {
          expect(error).toBeInstanceOf(DecodeError);
          expect(String((error as Error).message)).not.toContain(canary);
          expect(JSON.stringify(error)).not.toContain(canary);
          expect((error as DecodeError).place).toMatch(/^answer/);
        }
      }
    }
  });
});

describe('the class extension of the answers (FAM-2026-12-02)', () => {
  it('a child carries its place in group classes, and an answer without it is not understood', () => {
    expect(decodeChild(child('c1'), 'a').group).toEqual({ in_class: false, limit: { minutes: 60, today_minutes: 60, used_minutes: 0, remaining_minutes: 60 } });
    const { group: _dropped, ...without } = child('c1');
    expect(decodes(decodeChild, without)).toBe(false);
    expect(decodes(decodeChild, { ...child(), group: { in_class: 'yes', limit: child().group.limit } })).toBe(false);
    expect(decodes(decodeChild, { ...child(), group: { in_class: true, limit: { minutes: 1 } } })).toBe(false);
  });
  it('the options carry the class limit range', () => {
    expect(decodeMe(me(), 'a').options.class_limit_minutes).toEqual({ min: 15, max: 120, step: 15 });
    const { class_limit_minutes: _dropped, ...rest } = me().options;
    expect(decodes(decodeMe, { ...me(), options: rest })).toBe(false);
  });
  it('a class limit that was set says the minutes and the day', () => {
    expect(decodeClassLimitSet({ class_limit: { minutes: 45, applies_from: '2027-01-19' } }, 'a')).toEqual({ minutes: 45, applies_from: '2027-01-19' });
    expect(decodes(decodeClassLimitSet, { limit: { minutes: 45, applies_from: '2027-01-19' } })).toBe(false);
    expect(decodes(decodeClassLimitSet, { class_limit: { minutes: '45', applies_from: '2027-01-19' } })).toBe(false);
  });
});
