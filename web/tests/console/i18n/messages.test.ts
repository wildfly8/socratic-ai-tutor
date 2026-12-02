import { describe, expect, it } from 'vitest';
import { ALERT_KINDS, CLASS_STATUSES, DRIFT_KINDS, END_REASONS, FLOOR_HOLDERS, LUMI_STATES, PHASE_KINDS, ROOM_MODES, type CommandName } from '../../../src/console/api/types';
import { MESSAGE_KEYS, catalogs, en, format, ko, pickLocale } from '../../../src/console/i18n/messages';

const HANGUL = /[가-힣]/;
const places = (text: string): string[] => [...text.matchAll(/\{(\w+)\}/g)].map((m) => m[1] ?? '').sort();
const keys = [...MESSAGE_KEYS];
const IN_BOTH = new Set(['appName', 'languageNameKo', 'languageNameEn', 'alertAt']); // names, and a template that is only its places
const COMMANDS: CommandName[] = ['start', 'pause', 'resume', 'skip', 'cue', 'end', 'takeover', 'release', 'invite', 'remove', 'ack', 'ackAlert', 'openBreakout'];

describe('the two catalogs', () => {
  it('have the same keys, each once', () => {
    expect(new Set(keys).size).toBe(keys.length);
    expect(Object.keys(en).sort()).toEqual([...keys].sort());
    expect(catalogs.ko).toBe(ko);
    expect(catalogs.en).toBe(en);
  });
  it('have a text for every key: not empty, not padded', () => {
    for (const c of [ko, en]) for (const k of keys) {
      expect(c[k].trim(), k).not.toBe('');
      expect(c[k], k).toBe(c[k].trim());
    }
  });
  it('fill the same places in both languages', () => {
    for (const k of keys) expect(places(ko[k]), k).toEqual(places(en[k]));
  });
  it('are in their own language', () => {
    for (const k of keys) {
      if (IN_BOTH.has(k)) continue;
      expect(HANGUL.test(ko[k]), `ko ${k}`).toBe(true);
      expect(HANGUL.test(en[k]), `en ${k}`).toBe(false);
    }
  });
  it('have words for every value the view can hold and every command that can be done', () => {
    for (const v of CLASS_STATUSES) expect(keys).toContain(`status_${v}`);
    for (const v of PHASE_KINDS) expect(keys).toContain(`phaseKind_${v}`);
    for (const v of ROOM_MODES) expect(keys).toContain(`mode_${v}`);
    for (const v of FLOOR_HOLDERS) expect(keys).toContain(`floor_${v}`);
    for (const v of LUMI_STATES) expect(keys).toContain(`lumi_${v}`);
    for (const v of [...DRIFT_KINDS, 'other']) expect(keys).toContain(`drift_${v}`);
    for (const v of [...ALERT_KINDS, 'other']) for (const p of ['alert_', 'alertHint_', 'announce_']) expect(keys).toContain(`${p}${v}`);
    for (const v of END_REASONS) expect(keys).toContain(`endedReason_${v}`);
    for (const v of COMMANDS) expect(keys).toContain(`done_${v}`);
    for (const v of ['takeover', 'release', 'invite', 'remove', 'ackAlert']) expect(keys).toContain(`label_${v}`);
  });
  it('say in an alert which room, and in a safety alert nothing else that could name a cause', () => {
    for (const c of [ko, en]) {
      expect(places(c.alert_safety_hold)).toEqual(['room']);
      expect(places(c.alert_breakout_ack_lost)).toEqual(['room']);
      expect(places(c.alert_handed_back)).toEqual(['room']);
    }
  });
  it('write no price, no company, no score and nothing about how a child is doing', () => {
    const forbidden = /\b(price|pricing|paid|payment|discount|subscription|free of charge|offer)\b|가격|결제|무료|유료|할인|구독/i;
    const companies = /anthropic|claude|microsoft|azure|google|openai|nuance|kakao/i;
    const judging = /\b(score|rank|ranking|streak|better|worse|behind|ahead|average|percent|happy|sad|bored|frustrat\w*|proud|grade|transcript|progress|mistake)\b|점수|순위|연속|평균|기분|행복|슬픈|지루|자랑|등급|또래|진도|실수|대화 내용/i;
    const device = new RegExp(['cam' + 'era', 'micro' + 'phone', '카메' + '라', '마이' + '크'].join('|'), 'i');
    for (const c of [ko, en]) for (const k of keys) {
      expect(forbidden.test(c[k]), k).toBe(false);
      expect(companies.test(c[k]), k).toBe(false);
      expect(judging.test(c[k]), k).toBe(false);
      expect(device.test(c[k]), k).toBe(false);
    }
  });
  it('mark the draft in both languages', () => {
    expect(ko.draftBadge).toBe('초안');
    expect(en.draftBadge).toBe('Draft');
    expect(ko.draftBanner).toContain('초안');
    expect(en.draftBanner).toContain('Draft');
  });
  it('say that an acknowledgement changes nothing about a child, and that the screen never shows what children said', () => {
    expect(en.alertAckNote).toContain('changes nothing');
    expect(en.privacyNote).toContain('never shows what the children said');
    expect(ko.privacyNote).toContain('나오지 않습니다');
  });
  it('say Pacific time', () => {
    expect(en.pacificSuffix).toBe('Pacific time');
    expect(ko.pacificSuffix).toContain('태평양');
  });
});

describe('format', () => {
  it('fills every place, numbers included, and more than once', () => {
    expect(format('{a} and {b} and {a}', { a: 'x', b: 2 })).toBe('x and 2 and x');
    expect(format('{a}', { a: 0 })).toBe('0');
  });
  it('leaves a place with no value as it is', () => {
    expect(format('a {missing} b', {})).toBe('a {missing} b');
    expect(format('{constructor} {__proto__}', {})).toBe('{constructor} {__proto__}');
  });
  it('takes a value as it is', () => {
    expect(format('{a}', { a: '$& $1 $$' })).toBe('$& $1 $$');
  });
  it('fills each template with all of its places', () => {
    for (const k of keys) {
      const values = Object.fromEntries(places(en[k]).map((n) => [n, 'V']));
      expect(places(format(en[k], values)), k).toEqual([]);
      expect(places(format(ko[k], values)), k).toEqual([]);
    }
  });
});

describe('the language of the browser', () => {
  it('is Korean unless the first language the console speaks is English', () => {
    expect(pickLocale(['ko-KR', 'en-US'])).toBe('ko');
    expect(pickLocale(['en-US', 'ko-KR'])).toBe('en');
    expect(pickLocale([])).toBe('ko');
  });
});
