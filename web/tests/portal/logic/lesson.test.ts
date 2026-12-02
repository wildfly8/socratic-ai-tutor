import { describe, expect, it } from 'vitest';
import type { Child } from '../../../src/portal/api/types';
import { BLOCK_TEXT, startBlock, type StartBlock } from '../../../src/portal/logic/lesson';
import { MESSAGE_KEYS } from '../../../src/portal/i18n/messages';
import { child } from '../support/data';

const granted = (overrides: Partial<Child> = {}): Child => child('c1', { consent: { status: 'granted', scopes: ['core'], reconsent_needed: false }, ...overrides });

describe('whether a lesson can start', () => {
  it('can, with consent, no notice waiting, no lesson running and the minutes it needs', () => {
    expect(startBlock(granted(), 3)).toBeNull();
    expect(startBlock(granted({ limit: { minutes: 20, today_minutes: 20, used_minutes: 17, remaining_minutes: 3 } }), 3)).toBeNull(); // exactly three left
  });
  it('cannot with fewer minutes than a lesson needs', () => {
    expect(startBlock(granted({ limit: { minutes: 20, today_minutes: 20, used_minutes: 18, remaining_minutes: 2 } }), 3)).toBe('daily_limit_reached');
    expect(startBlock(granted({ limit: { minutes: 20, today_minutes: 20, used_minutes: 20, remaining_minutes: 0 } }), 3)).toBe('daily_limit_reached');
  });
  it('asks for the number of minutes that the server says, not one of its own', () => {
    const two = granted({ limit: { minutes: 20, today_minutes: 20, used_minutes: 18, remaining_minutes: 2 } });
    expect(startBlock(two, 2)).toBeNull();
    expect(startBlock(two, 3)).toBe('daily_limit_reached');
  });
  it('cannot while a lesson runs', () => {
    expect(startBlock(granted({ lesson: { running: true } }), 3)).toBe('lesson_running');
  });
  it('cannot while the child is in a group class: a child is never in a lesson and a class at once', () => {
    expect(startBlock(granted({ group: { in_class: true, limit: { minutes: 60, today_minutes: 60, used_minutes: 0, remaining_minutes: 60 } } }), 3)).toBe('in_class');
    expect(startBlock(granted({ lesson: { running: true }, group: { in_class: true, limit: { minutes: 60, today_minutes: 60, used_minutes: 0, remaining_minutes: 60 } } }), 3)).toBe('lesson_running');
  });
  it('cannot while a safety notice waits', () => {
    expect(startBlock(granted({ safety: { pending: ['event-1'] } }), 3)).toBe('safety_notice_pending');
  });
  it('cannot without consent, in each state that is not granted', () => {
    for (const status of ['none', 'revoked'] as const) expect(startBlock(granted({ consent: { status, scopes: [], reconsent_needed: false } }), 3), status).toBe('consent_needed');
  });
  it('cannot for a child whose deletion was asked for', () => {
    expect(startBlock(granted({ consent: { status: 'deleted', scopes: [], reconsent_needed: false } }), 3)).toBe('deleted');
  });
  it('says the first of the gates reasons, in the gates own order: consent, notice, lesson, minutes', () => {
    const everything = granted({
      consent: { status: 'none', scopes: [], reconsent_needed: false },
      safety: { pending: ['e'] },
      lesson: { running: true },
      limit: { minutes: 20, today_minutes: 20, used_minutes: 20, remaining_minutes: 0 },
    });
    expect(startBlock(everything, 3)).toBe('consent_needed');
    expect(startBlock({ ...everything, consent: { status: 'granted', scopes: ['core'], reconsent_needed: false } }, 3)).toBe('safety_notice_pending');
    expect(startBlock({ ...everything, consent: { status: 'granted', scopes: ['core'], reconsent_needed: false }, safety: { pending: [] } }, 3)).toBe('lesson_running');
    expect(startBlock({ ...everything, consent: { status: 'granted', scopes: ['core'], reconsent_needed: false }, safety: { pending: [] }, lesson: { running: false } }, 3)).toBe('daily_limit_reached');
    expect(startBlock({ ...everything, consent: { status: 'deleted', scopes: [], reconsent_needed: false } }, 3)).toBe('deleted');
  });
});

describe('the words for each reason', () => {
  it('has a message for every reason, and every one is a plain state of the catalog', () => {
    const reasons: StartBlock[] = ['deleted', 'consent_needed', 'safety_notice_pending', 'lesson_running', 'in_class', 'daily_limit_reached'];
    expect(Object.keys(BLOCK_TEXT).sort()).toEqual([...reasons].sort());
    for (const reason of reasons) expect(MESSAGE_KEYS).toContain(BLOCK_TEXT[reason]);
    expect(BLOCK_TEXT.consent_needed).toBe('state_consent_needed');
    expect(BLOCK_TEXT.daily_limit_reached).toBe('state_daily_limit_reached');
    expect(BLOCK_TEXT.deleted).toBe('state_consent_deleted');
    expect(BLOCK_TEXT.in_class).toBe('state_in_class');
  });
});
