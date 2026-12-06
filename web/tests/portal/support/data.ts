/** Synthetic data for the portal's tests: invented learners, nicknames and wording. Nothing here is real, and nothing is a legal text. */

import type { ConsentOffer, ConsentView, DeletionChallenge, GuardianMe, Learner, LearnerMe, LegalText, Processor, Progress, Texts } from '../../../src/portal/api/types';

export const OFFER_VERSION = 'ai-notice-draft-0123456789ab';

const options = {
  scopes: ['audio', 'core', 'research'],
  min_start_minutes: 3,
  purge_days: 7,
  ai_notice_version: OFFER_VERSION,
};

export function guardianMe(overrides: Partial<GuardianMe> = {}): GuardianMe {
  return { role: 'guardian', learner_ids: ['c1'], csrf_token: 'token-1', options: { ...options, limit_minutes: { min: 10, max: 60, default: 20, step: 5 } }, ...overrides };
}

export function adultMe(overrides: Partial<LearnerMe> = {}): LearnerMe {
  return { role: 'adult', learner_id: 'a1', csrf_token: 'token-2', options: { ...options, limit_minutes: { min: 10, max: 120, default: 30, step: 10 } }, ...overrides };
}

export function minorMe(overrides: Partial<LearnerMe> = {}): LearnerMe {
  return { role: 'minor', learner_id: 'm1', csrf_token: 'token-3', options: { ...options, limit_minutes: null }, ...overrides };
}

export function learner(id = 'c1', overrides: Partial<Learner> = {}): Learner {
  return {
    learner_id: id,
    profile: { nickname: 'Bori', band: 'minor', jurisdiction: 'region-a', time_zone: 'Region/Zone', contact: null },
    consent: { status: 'none', scopes: [], reconsent_needed: false },
    limit: { minutes: 20, today_minutes: 20, used_minutes: 0, remaining_minutes: 20 },
    lesson: { running: false },
    safety: { pending: [] },
    ...overrides,
  };
}

export const grantedLearner = (id = 'c1', overrides: Partial<Learner> = {}): Learner =>
  learner(id, { consent: { status: 'granted', scopes: ['core'], reconsent_needed: false }, ...overrides });

export const adultLearner = (overrides: Partial<Learner> = {}): Learner =>
  learner('a1', { profile: { nickname: 'Dana', band: 'adult', jurisdiction: 'region-a', time_zone: 'Region/Zone', contact: { channel: 'email', address: 'dana@example.invalid' } }, ...overrides });

const text = (name: string, draft: boolean): LegalText => ({ draft, title: `Test title ${name}`, paragraphs: [`Test paragraph ${name} one`, `Test paragraph ${name} two`] });

export const TEXT_IDS = [
  'ai_notice', 'consent_intro_adult', 'consent_intro_guardian', 'consent_core', 'consent_audio', 'consent_research', 'minor_assent', 'data_minimisation',
  'disclosure_intro', 'declaration_help', 'under_13_refusal', 'not_open_yet', 'verification_help', 'revocation_info', 'deletion_info', 'safety_notice',
];

export function texts(draft = true, only: readonly string[] = TEXT_IDS): Texts {
  return { ai_notice_version: OFFER_VERSION, draft, texts: Object.fromEntries(only.map((id) => [id, text(id, draft)])) };
}

export const processor = (name: string, retention: string, ...scopes: string[]): Processor => ({
  entry_hash: `hash-${name}`,
  processor: `${name} Speech`,
  legal_entity: `${name} Inc`,
  region: 'region-c',
  purpose: `purpose of ${name}`,
  data_categories: ['transcripts', 'audio'],
  retention,
  scopes,
});

export function offer(overrides: Partial<ConsentOffer> = {}): ConsentOffer {
  return {
    ai_notice_version: OFFER_VERSION,
    scopes: ['audio', 'core', 'research'],
    processors: [processor('Alpha', 'deleted after 30 days', 'core'), processor('Beta', '', 'core'), processor('Gamma', 'not kept', 'audio')],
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
    cut_off: 3,
    met: [
      { concept: 'fractions', day: '2027-01-18' },
      { concept: 'ratios', day: '2027-01-19' },
    ],
    articulated: [{ concept: 'fractions', day: '2027-01-18' }],
    understood: ['fractions'],
    sessions_completed: 2,
    active_minutes: 21,
    complete: true,
    text: 'Progress\nConcepts met: 2',
    ...overrides,
  };
}

export const challenge = (overrides: Partial<DeletionChallenge> = {}): DeletionChallenge => ({ challenge: 'challenge-1', expires_in_s: 600, purge_within_days: 7, ...overrides });
