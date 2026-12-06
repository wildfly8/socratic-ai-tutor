import { describe, expect, it } from 'vitest';
import { MESSAGE_KEYS, catalog, en, pickLocale } from '../../src/i18n/messages';

/** Hangul, in every block it is written in: the talk screen is English only (VOX-D25). */
const HANGUL = /\p{Script=Hangul}/u;

describe('the message catalog', () => {
  it('is one English catalog, with every message filled in and no other', () => {
    expect(Object.keys(en).sort()).toEqual([...MESSAGE_KEYS].sort());
    for (const key of MESSAGE_KEYS) expect(en[key].trim().length).toBeGreaterThan(0);
    expect(catalog).toBe(en);
  });
  it('is written in Latin letters: no Hangul anywhere', () => {
    for (const key of MESSAGE_KEYS) {
      expect(en[key], key).not.toMatch(HANGUL);
      expect(en[key], key).toMatch(/[A-Za-z]/);
    }
  });
  it('names the lesson ending in the learner’s own terms, not a child’s or a guardian’s', () => {
    expect(en.fenced).toBe('This lesson is continuing in another window. You can close this one.');
    expect(en.ended).toBe('The lesson has ended.');
    const all = MESSAGE_KEYS.map((key) => en[key]).join(' ');
    expect(all).not.toMatch(/\b(?:child|children|kid|grown-up|tablet|guardian|parent|well done)\b/i);
  });
  it('labels every control with a word, so that none is a picture alone', () => {
    for (const key of ['start', 'talk', 'stop', 'retry', 'retryMic', 'send', 'transcript'] as const) expect(en[key]).toMatch(/^[A-Z][a-z]+/);
  });
  it('never puts a placeholder, a markup tag or a line break in a message', () => {
    for (const key of MESSAGE_KEYS) expect(en[key]).not.toMatch(/[{}<>\n]/);
  });
  it('states the limit of a typed message as the gateway keeps it', () => {
    expect(en.typeTooLong).toContain('2,000');
  });
});

describe('pickLocale (kept for the family portal, which has two languages until it has its own picker)', () => {
  it('is Korean unless the first language of the browser that the portal understands is English', () => {
    expect(pickLocale(['ko-KR', 'en-US'])).toBe('ko');
    expect(pickLocale(['en-US', 'ko-KR'])).toBe('en');
    expect(pickLocale(['EN-gb'])).toBe('en');
    expect(pickLocale(['fr-FR', 'en-US'])).toBe('en');
    expect(pickLocale(['fr-FR'])).toBe('ko');
    expect(pickLocale([])).toBe('ko');
    expect(pickLocale(undefined)).toBe('ko');
    expect(pickLocale(['', 'en'])).toBe('en');
  });
});
