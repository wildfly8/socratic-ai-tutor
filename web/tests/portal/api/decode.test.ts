import fc from 'fast-check';
import { describe, expect, it } from 'vitest';
import {
  DecodeError,
  bool,
  decodeAcknowledged,
  decodeChallenge,
  decodeInvitation,
  decodeLearner,
  decodeLearners,
  decodeOwn,
  decodeConsentDone,
  decodeConsentView,
  decodeCsrf,
  decodeDeletionRequested,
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
import { adultLearner, adultMe, challenge, consentView, guardianMe, learner, minorMe, progress, texts } from '../support/data';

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
    const sign = { guardian: { kind: 'development', choices: ['alpha'] }, learner: { kind: 'development', choices: [] }, enrolment: { open: true, bands: ['minor'], jurisdictions: ['region-a'] } };
    expect(decodeSignInOptions(sign, 'a')).toEqual(sign);
    expect(decodeMe(guardianMe(), 'a')).toEqual(guardianMe());
    expect(decodeMe(adultMe(), 'a')).toEqual(adultMe());
    expect(decodeLearner(learner('c1'), 'a')).toEqual(learner('c1'));
    expect(decodeLearners({ learners: [learner('c1'), learner('c2')] }, 'a')).toEqual([learner('c1'), learner('c2')]);
    expect(decodeLearners({ learners: [] }, 'a')).toEqual([]);
    expect(decodeConsentView(consentView('granted'), 'a')).toEqual(consentView('granted'));
    expect(decodeTexts(texts(), 'a')).toEqual(texts());
    expect(decodeProgress(progress(), 'a')).toEqual(progress());
  });
  it('is a minor whose options carry no limit range, as the server omits it', () => {
    const { limit_minutes: _omitted, ...options } = minorMe().options;
    const decoded = decodeMe({ ...minorMe(), options }, 'a');
    expect(decoded.role).toBe('minor');
    expect(decoded.options.limit_minutes).toBeNull();
  });
  it('is a learner own screen: an adults whole account, a minors nickname alone', () => {
    expect(decodeOwn({ role: 'adult', ...adultLearner() }, 'a')).toEqual({ role: 'adult', learner: adultLearner() });
    expect(decodeOwn({ role: 'minor', learner_id: 'm1', profile: { nickname: 'Mina', band: 'minor' } }, 'a')).toEqual({ role: 'minor', learner_id: 'm1', nickname: 'Mina' });
    expect(decodes(decodeOwn, { role: 'minor', learner_id: 'm1' })).toBe(false);
  });
  it('is a learner with no profile once deletion was asked for', () => {
    const deleted = learner('c1', { profile: null, consent: { status: 'deleted', scopes: [], reconsent_needed: false } });
    expect(decodeLearner(deleted, 'a')).toEqual(deleted);
  });
  it('is a progress report whose text may be none', () => {
    expect(decodeProgress(progress({ text: null }), 'a').text).toBeNull();
    expect(decodes(decodeProgress, { ...progress(), met: 'none' })).toBe(false);
  });
  it('is only the four consent states', () => {
    for (const status of ['none', 'granted', 'revoked', 'deleted']) expect(decodes(decodeLearner, { ...learner(), consent: { status, scopes: [], reconsent_needed: false } })).toBe(true);
    for (const status of ['pending', 'GRANTED', '', null]) expect(decodes(decodeLearner, { ...learner(), consent: { status, scopes: [], reconsent_needed: false } }), String(status)).toBe(false);
  });
  it('unwraps the small answers of the changes', () => {
    expect(decodeConsentDone({ consent: { status: 'granted', scopes: ['core'], reconsent_needed: false } }, 'a')).toEqual({ status: 'granted', scopes: ['core'], reconsent_needed: false });
    expect(decodeLimitSet({ limit: { minutes: 15, applies_from: '2027-01-19' } }, 'a')).toEqual({ minutes: 15, applies_from: '2027-01-19' });
    expect(decodeInvitation({ invitation: { code: 'c', expires_in_s: 900 } }, 'a')).toEqual({ code: 'c', expires_in_s: 900 });
    expect(decodeLessonStopped({ lesson: { running: false } }, 'a')).toEqual({ running: false });
    expect(decodeAcknowledged({ safety: { pending_count: 1 } }, 'a')).toEqual({ pending_count: 1 });
    expect(decodeChallenge({ deletion: challenge() }, 'a')).toEqual(challenge());
    expect(decodeDeletionRequested({ deletion: { state: 'requested', purge_within_days: 7 } }, 'a')).toEqual({ state: 'requested', purge_within_days: 7 });
    expect(decodeCsrf({ csrf_token: 't' }, 'a')).toEqual({ csrf_token: 't' });
  });
  it('refuses an answer that lacks what the screens need, one key at a time', () => {
    const whole = learner('c1') as unknown as Record<string, unknown>;
    for (const key of Object.keys(whole)) {
      const { [key]: _gone, ...rest } = whole;
      expect(decodes(decodeLearner, rest), key).toBe(false);
    }
    const account = guardianMe() as unknown as Record<string, unknown>;
    for (const key of Object.keys(account)) {
      const { [key]: _gone, ...rest } = account;
      expect(decodes(decodeMe, rest), key).toBe(false);
    }
    expect(decodes(decodeMe, { ...account, options: { ...guardianMe().options, purge_days: '7' } })).toBe(false);
  });
});

describe('a decoder is total', () => {
  const everyDecoder: [string, Decoder<unknown>][] = [
    ['learner', decodeLearner],
    ['learners', decodeLearners],
    ['own', decodeOwn],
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
    const word = fc.record({ concept: fc.string(), day: fc.string() });
    const valid = fc.record({
      cut_off: fc.integer({ min: 0, max: 1000 }),
      met: fc.array(word, { maxLength: 4 }),
      articulated: fc.array(word, { maxLength: 4 }),
      understood: fc.array(fc.string(), { maxLength: 4 }),
      sessions_completed: fc.integer({ min: 0, max: 100 }),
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
    for (const bad of [{ learner_id: canary, profile: canary }, { learner_id: 5, profile: { nickname: canary } }, canary, [canary], { learners: [{ learner_id: canary }] }]) {
      for (const decoder of [decodeLearner, decodeLearners]) {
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
