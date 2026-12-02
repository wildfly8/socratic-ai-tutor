/** Synthetic data for the portal's tests: invented guardians' children, nicknames and wording. Nothing here is real, and nothing is a legal text. */

import type { Child, ConsentOffer, ConsentView, DeletionChallenge, LegalText, Me, Processor, Progress, Texts } from '../../../src/portal/api/types';

export const OFFER_VERSION = 'ai-notice-draft-0123456789ab';

export function me(overrides: Partial<Me> = {}): Me {
  return {
    child_ids: ['c1'],
    csrf_token: 'token-1',
    options: {
      scopes: ['audio', 'core', 'group_session', 'research'],
      interests: ['animals', 'colors', 'music', 'numbers', 'shapes', 'sports', 'stories', 'vehicles'],
      age_bands: [4, 5, 6],
      limit_minutes: { min: 10, max: 60, step: 5 },
      class_limit_minutes: { min: 15, max: 120, step: 15 },
      lesson_minutes: 12,
      min_start_minutes: 3,
      purge_days: 7,
      ai_notice_version: OFFER_VERSION,
    },
    ...overrides,
  };
}

export function child(id = 'c1', overrides: Partial<Child> = {}): Child {
  return {
    child_id: id,
    profile: { nickname: 'Bori', age_band: 5, interests: ['music'] },
    consent: { status: 'none', scopes: [], reconsent_needed: false },
    limit: { minutes: 20, today_minutes: 20, used_minutes: 0, remaining_minutes: 20 },
    lesson: { running: false },
    group: { in_class: false, limit: { minutes: 60, today_minutes: 60, used_minutes: 0, remaining_minutes: 60 } },
    safety: { pending: [] },
    ...overrides,
  };
}

export const grantedChild = (id = 'c1', overrides: Partial<Child> = {}): Child =>
  child(id, { consent: { status: 'granted', scopes: ['core'], reconsent_needed: false }, ...overrides });

const text = (name: string, draft: boolean): LegalText => ({
  draft,
  ko: { title: `시험 제목 ${name}`, paragraphs: [`시험 문단 ${name} 하나`, `시험 문단 ${name} 둘`] },
  en: { title: `Test title ${name}`, paragraphs: [`Test paragraph ${name} one`, `Test paragraph ${name} two`] },
});

export const TEXT_IDS = ['ai_notice', 'consent_intro', 'consent_core', 'consent_audio', 'consent_research', 'consent_group_session', 'classmate_notice', 'class_disclosure_note', 'child_assent', 'data_minimisation', 'disclosure_intro', 'form_reference_help', 'revocation_info', 'deletion_info', 'safety_notice'];

export function texts(draft = true, only: readonly string[] = TEXT_IDS): Texts {
  return { ai_notice_version: OFFER_VERSION, draft, texts: Object.fromEntries(only.map((id) => [id, text(id, draft)])) };
}

export const processor = (name: string, ...scopes: string[]): Processor => ({
  entry_hash: `hash-${name}`,
  processor: `${name} Speech`,
  legal_entity: `${name} Inc`,
  region: 'koreacentral',
  purpose: `purpose of ${name}`,
  data_categories: ['transcripts', 'audio'],
  scopes,
});

export function offer(overrides: Partial<ConsentOffer> = {}): ConsentOffer {
  return {
    ai_notice_version: OFFER_VERSION,
    scopes: ['audio', 'core', 'group_session', 'research'],
    processors: [processor('Alpha', 'core'), processor('Beta', 'core'), processor('Gamma', 'audio')],
    ...overrides,
  };
}

export const consentView = (status: ConsentView['consent']['status'] = 'none', overrides: Partial<ConsentView> = {}): ConsentView => ({
  consent: { status, scopes: status === 'granted' ? ['core'] : [], reconsent_needed: false },
  offer: offer(),
  ...overrides,
});

export function progress(overrides: Partial<Progress> = {}): Progress {
  return {
    language: 'en',
    cut_off: 3,
    met: [
      { word: 'brave', day: '2027-01-18' },
      { word: 'calm', day: '2027-01-19' },
    ],
    recalled: [{ word: 'brave', day: '2027-01-18' }],
    mastered: ['brave'],
    lessons_completed: 2,
    active_minutes: 21,
    complete: true,
    text: 'Your child\'s English progress\nWords met: 2',
    ...overrides,
  };
}

export const challenge = (overrides: Partial<DeletionChallenge> = {}): DeletionChallenge => ({ challenge: 'challenge-1', expires_in_s: 600, purge_within_days: 7, ...overrides });
