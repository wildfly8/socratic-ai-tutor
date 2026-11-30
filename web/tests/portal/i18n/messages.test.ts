import { describe, expect, it } from 'vitest';
import { MESSAGE_KEYS, catalogs, en, format, ko, pickLocale } from '../../../src/portal/i18n/messages';

const HANGUL = /[가-힣]/;
const PLACE = /\{(\w+)\}/g;
const places = (text: string): string[] => [...text.matchAll(PLACE)].map((match) => match[1] ?? '').sort();
const keys = [...MESSAGE_KEYS];
const IN_BOTH_LANGUAGES = new Set(['appName', 'languageNameKo', 'languageNameEn']); // names, written in their own language in each catalog

describe('the two catalogs', () => {
  it('have the same keys as the list, each once, in Korean and in English', () => {
    expect(new Set(keys).size).toBe(keys.length);
    expect(Object.keys(ko).sort()).toEqual([...keys].sort());
    expect(Object.keys(en).sort()).toEqual([...keys].sort());
    expect(catalogs.ko).toBe(ko);
    expect(catalogs.en).toBe(en);
  });
  it('have a text for every key: not empty, not padded', () => {
    for (const catalog of [ko, en]) {
      for (const key of keys) {
        const text = catalog[key];
        expect(text.trim(), key).not.toBe('');
        expect(text, key).toBe(text.trim());
      }
    }
  });
  it('fill the same places in both languages, so that no value is lost in one', () => {
    for (const key of keys) expect(places(ko[key]), key).toEqual(places(en[key]));
  });
  it('are in their own language: Korean has Hangul and English has none, but for the names', () => {
    for (const key of keys) {
      if (IN_BOTH_LANGUAGES.has(key)) continue;
      expect(HANGUL.test(ko[key]), `ko ${key}`).toBe(true);
      expect(HANGUL.test(en[key]), `en ${key}`).toBe(false);
    }
    expect(ko.languageNameKo).toBe('한국어');
    expect(en.languageNameEn).toBe('English');
  });
  it('write no legal wording, no price and no claim about a company: those are the servers and the owners', () => {
    const forbidden = /\b(price|pricing|paid|payment|discount|subscription|free of charge|offer)\b|가격|결제|무료|유료|할인|구독/i;
    const companies = /anthropic|claude|microsoft|azure|google|openai|nuance|kakao/i;
    for (const catalog of [ko, en]) {
      for (const key of keys) {
        expect(forbidden.test(catalog[key]), key).toBe(false);
        expect(companies.test(catalog[key]), key).toBe(false);
      }
    }
  });
  it('say nothing of a score, a comparison, a streak or how a child felt', () => {
    const judging = /\b(score|rank|ranking|streak|better|worse|behind|ahead|average|percent|happy|sad|bored|frustrat\w*|proud|grade)\b|점수|순위|연속|평균|기분|행복|슬픈|지루|자랑|등급|또래/i;
    for (const catalog of [ko, en]) for (const key of keys) expect(judging.test(catalog[key]), key).toBe(false);
  });
  it('never name the camera or the microphone: the portal asks the browser for neither', () => {
    const device = new RegExp(['cam' + 'era', 'micro' + 'phone', '카메' + '라', '마이' + '크'].join('|'), 'i');
    for (const catalog of [ko, en]) for (const key of keys) expect(device.test(catalog[key]), key).toBe(false);
  });
  it('speak of a lesson, a notice, a deletion and a limit in the plain words that the plain states are', () => {
    expect(ko.state_daily_limit_reached).toContain('내일');
    expect(en.state_daily_limit_reached).toContain('tomorrow');
    expect(ko.state_limit_out_of_range).toContain('10');
    expect(ko.state_limit_out_of_range).toContain('60');
    expect(en.state_limit_out_of_range).toContain('10');
    expect(en.state_limit_out_of_range).toContain('60');
    expect(en.deletionNoUndo).toContain('cannot be undone');
    expect(ko.deletionNoUndo).toContain('되돌릴 수 없');
  });
  it('mark the draft in both languages', () => {
    expect(ko.draftBadge).toBe('초안');
    expect(en.draftBadge).toBe('Draft');
    expect(ko.draftBanner).toContain('초안');
    expect(en.draftBanner).toContain('draft');
  });
});

describe('format', () => {
  it('fills every place, numbers included, and more than once', () => {
    expect(format('{a} and {b} and {a}', { a: 'x', b: 2 })).toBe('x and 2 and x');
    expect(format('오늘 {used}분 / {limit}분', { used: 5, limit: 20 })).toBe('오늘 5분 / 20분');
    expect(format('no places', { a: 1 })).toBe('no places');
  });
  it('leaves a place that has no value as it is, so that a missing value is seen', () => {
    expect(format('a {missing} b', {})).toBe('a {missing} b');
    expect(format('{constructor} {toString} {__proto__}', {})).toBe('{constructor} {toString} {__proto__}');
  });
  it('takes a value as it is: the special patterns of a replacement mean nothing', () => {
    expect(format('{a}', { a: '$& $1 $$ $`' })).toBe('$& $1 $$ $`');
    expect(format('{a}', { a: '{b}' })).toBe('{b}');
    expect(format('{a}', { a: 0 })).toBe('0');
  });
  it('fills each template of the catalogs with all of its places', () => {
    for (const key of keys) {
      const values = Object.fromEntries(places(en[key]).map((name) => [name, 'V']));
      expect(places(format(en[key], values)), key).toEqual([]);
      expect(places(format(ko[key], values)), key).toEqual([]);
    }
  });
});

describe('the language of the browser', () => {
  it('is Korean unless the first of its languages that the portal speaks is English', () => {
    expect(pickLocale(['ko-KR', 'en-US'])).toBe('ko');
    expect(pickLocale(['en-US', 'ko-KR'])).toBe('en');
    expect(pickLocale(['fr-FR', 'en-GB'])).toBe('en');
    expect(pickLocale(['fr-FR'])).toBe('ko');
    expect(pickLocale([])).toBe('ko');
    expect(pickLocale(undefined)).toBe('ko');
  });
});
