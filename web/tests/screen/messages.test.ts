import { describe, expect, it } from 'vitest';
import { MESSAGE_KEYS, catalogs, en, ko, pickLocale } from '../../src/i18n/messages';

describe('the message catalog', () => {
  it('has the same messages in Korean and in English, every one filled in', () => {
    expect(Object.keys(ko).sort()).toEqual([...MESSAGE_KEYS].sort());
    expect(Object.keys(en).sort()).toEqual([...MESSAGE_KEYS].sort());
    for (const catalog of [ko, en]) for (const key of MESSAGE_KEYS) expect(catalog[key].trim().length).toBeGreaterThan(0);
  });
  it('writes the Korean messages in Hangul and the English ones in Latin letters', () => {
    for (const key of MESSAGE_KEYS) {
      if (key === 'appName') continue; // a brand name is the same in both
      expect(ko[key]).toMatch(/[가-힣]/);
      expect(en[key]).not.toMatch(/[가-힣]/);
    }
  });
  it('tells the guardian, in both languages, that the lesson continues on another tablet', () => {
    expect(en.fenced).toBe('This lesson is continuing on another tablet');
    expect(ko.fenced).toBe('이 수업은 다른 태블릿에서 계속되고 있어요');
  });
  it('never puts a placeholder, a markup tag or a line break in a message', () => {
    for (const catalog of [ko, en]) for (const key of MESSAGE_KEYS) expect(catalog[key]).not.toMatch(/[{}<>\n]/);
  });
  it('names the catalogs by locale, Korean first', () => {
    expect(Object.keys(catalogs)).toEqual(['ko', 'en']);
    expect(catalogs.ko).toBe(ko);
    expect(catalogs.en).toBe(en);
  });
});

describe('pickLocale', () => {
  it('is Korean unless the first language of the browser that the screen understands is English', () => {
    expect(pickLocale(['ko-KR', 'en-US'])).toBe('ko');
    expect(pickLocale(['ko'])).toBe('ko');
    expect(pickLocale(['en-US', 'ko-KR'])).toBe('en');
    expect(pickLocale(['en'])).toBe('en');
    expect(pickLocale(['EN-gb'])).toBe('en');
    expect(pickLocale(['fr-FR', 'en-US'])).toBe('en');
    expect(pickLocale(['fr-FR', 'ko-KR'])).toBe('ko');
    expect(pickLocale(['fr-FR'])).toBe('ko');
    expect(pickLocale([])).toBe('ko');
    expect(pickLocale(undefined)).toBe('ko');
    expect(pickLocale(['', 'en'])).toBe('en');
  });
});
