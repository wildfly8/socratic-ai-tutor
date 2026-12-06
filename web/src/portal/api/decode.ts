/**
 * Decoders for what the portal's API answers. A decoder is total: every input gives a value or a `DecodeError` that names the place
 * in the shape and never quotes the input (an answer holds a learner's nickname; it must not end up in a message).
 */

import type {
  ConsentOffer,
  ConsentState,
  ConsentView,
  Contact,
  DatedConcept,
  DeletionChallenge,
  EnrolmentOptions,
  Invitation,
  LegalText,
  Learner,
  LimitRange,
  LimitSet,
  LimitState,
  Me,
  Options,
  Own,
  Persona,
  Processor,
  Profile,
  Progress,
  SignInOptions,
  Texts,
} from './types';

export class DecodeError extends Error {
  readonly place: string;
  constructor(place: string) {
    super(`the answer does not have the expected shape at ${place}`);
    this.name = 'DecodeError';
    this.place = place;
  }
}

export type Decoder<T> = (value: unknown, place: string) => T;

const fail = (place: string): never => {
  throw new DecodeError(place);
};

export const str: Decoder<string> = (value, place) => (typeof value === 'string' ? value : fail(place));
export const bool: Decoder<boolean> = (value, place) => (typeof value === 'boolean' ? value : fail(place));
export const int: Decoder<number> = (value, place) => (typeof value === 'number' && Number.isSafeInteger(value) ? value : fail(place));

export const nullable =
  <T>(inner: Decoder<T>): Decoder<T | null> =>
  (value, place) =>
    value === null ? null : inner(value, place);

/** A key that the server leaves out when it has nothing to say: absent (or null) is null, anything else is decoded. */
export const optional =
  <T>(inner: Decoder<T>): Decoder<T | null> =>
  (value, place) =>
    value === undefined || value === null ? null : inner(value, place);

export const list =
  <T>(inner: Decoder<T>): Decoder<T[]> =>
  (value, place) =>
    Array.isArray(value) ? value.map((item, index) => inner(item, `${place}[${index}]`)) : fail(place);

export const oneOf =
  <T extends string>(...allowed: readonly T[]): Decoder<T> =>
  (value, place) =>
    typeof value === 'string' && (allowed as readonly string[]).includes(value) ? (value as T) : fail(place);

/** A record with the keys of `shape` (more keys are not an error: the server may say more than the screens use). */
export const record =
  <T extends object>(shape: { [K in keyof T]-?: Decoder<T[K]> }): Decoder<T> =>
  (value, place) => {
    if (typeof value !== 'object' || value === null || Array.isArray(value)) return fail(place);
    const out: Record<string, unknown> = {};
    for (const key of Object.keys(shape) as (keyof T & string)[]) {
      out[key] = shape[key](Object.hasOwn(value, key) ? (value as Record<string, unknown>)[key] : undefined, `${place}.${key}`);
    }
    return out as T;
  };

/** An object whose every key is a name and every value is decoded alike. */
export const dictionary =
  <T>(inner: Decoder<T>): Decoder<Record<string, T>> =>
  (value, place) => {
    if (typeof value !== 'object' || value === null || Array.isArray(value)) return fail(place);
    const out: Record<string, T> = {};
    for (const [key, item] of Object.entries(value)) out[key] = inner(item, `${place}.${key}`);
    return out;
  };

/** The one key of an object that names its shape, read before the rest is: what the answer is is said first. */
const tagOf = (value: unknown, key: string, place: string): string => {
  if (typeof value !== 'object' || value === null || Array.isArray(value)) return fail(place);
  const tag = Object.hasOwn(value, key) ? (value as Record<string, unknown>)[key] : undefined;
  return typeof tag === 'string' ? tag : fail(`${place}.${key}`);
};

const status = oneOf('none', 'granted', 'revoked', 'deleted');
const band = oneOf('minor', 'adult');

const persona: Decoder<Persona> = record<Persona>({ kind: str, choices: list(str) });
const enrolment: Decoder<EnrolmentOptions> = record<EnrolmentOptions>({ open: bool, bands: list(str), jurisdictions: list(str) });
export const decodeSignInOptions: Decoder<SignInOptions> = record<SignInOptions>({ guardian: persona, learner: persona, enrolment });

const limitRange: Decoder<LimitRange> = record<LimitRange>({ min: int, max: int, default: int, step: int });
const options: Decoder<Options> = record<Options>({
  scopes: list(str),
  min_start_minutes: int,
  purge_days: int,
  ai_notice_version: str,
  limit_minutes: optional(limitRange), // a minor's own screen has none
});

const guardianMe = record<{ role: 'guardian'; learner_ids: string[]; csrf_token: string; options: Options }>({
  role: oneOf('guardian'),
  learner_ids: list(str),
  csrf_token: str,
  options,
});
const learnerMe = record<{ role: 'minor' | 'adult'; learner_id: string; csrf_token: string; options: Options }>({
  role: band,
  learner_id: str,
  csrf_token: str,
  options,
});
export const decodeMe: Decoder<Me> = (value, place) => (tagOf(value, 'role', place) === 'guardian' ? guardianMe(value, place) : learnerMe(value, place));

const contact: Decoder<Contact> = record<Contact>({ channel: str, address: str });
const profile: Decoder<Profile> = record<Profile>({ nickname: str, band, jurisdiction: str, time_zone: str, contact: optional(contact) });
const consentState: Decoder<ConsentState> = record<ConsentState>({ status, scopes: list(str), reconsent_needed: bool });
const limitState: Decoder<LimitState> = record<LimitState>({ minutes: int, today_minutes: int, used_minutes: int, remaining_minutes: int });

export const decodeLearner: Decoder<Learner> = record<Learner>({
  learner_id: str,
  profile: nullable(profile),
  consent: consentState,
  limit: limitState,
  lesson: record<Learner['lesson']>({ running: bool }),
  safety: record<Learner['safety']>({ pending: list(str) }),
});

export const decodeLearners: Decoder<Learner[]> = (value, place) => record<{ learners: Learner[] }>({ learners: list(decodeLearner) })(value, place).learners;

const ownMinor = record<{ learner_id: string; profile: { nickname: string } }>({ learner_id: str, profile: record<{ nickname: string }>({ nickname: str }) });

/** A learner's own screen: a minor's holds a nickname and nothing else, an adult's is the whole of their account. */
export const decodeOwn: Decoder<Own> = (value, place) => {
  if (tagOf(value, 'role', place) === 'adult') return { role: 'adult', learner: decodeLearner(value, place) };
  const minor = ownMinor(value, place);
  return { role: 'minor', learner_id: minor.learner_id, nickname: minor.profile.nickname };
};

const processor: Decoder<Processor> = record<Processor>({
  entry_hash: str,
  processor: str,
  legal_entity: str,
  region: str,
  purpose: str,
  data_categories: list(str),
  retention: str,
  scopes: list(str),
});
const offer: Decoder<ConsentOffer> = record<ConsentOffer>({ ai_notice_version: str, scopes: list(str), processors: list(processor) });
export const decodeConsentView: Decoder<ConsentView> = record<ConsentView>({ consent: consentState, offer });
export const decodeConsentDone: Decoder<ConsentState> = (value, place) => record<{ consent: ConsentState }>({ consent: consentState })(value, place).consent;

const legalText: Decoder<LegalText> = record<LegalText>({ draft: bool, title: str, paragraphs: list(str) });
export const decodeTexts: Decoder<Texts> = record<Texts>({ ai_notice_version: str, draft: bool, texts: dictionary(legalText) });

const dated: Decoder<DatedConcept> = record<DatedConcept>({ concept: str, day: str });
export const decodeProgress: Decoder<Progress> = record<Progress>({
  cut_off: int,
  met: list(dated),
  articulated: list(dated),
  understood: list(str),
  sessions_completed: int,
  active_minutes: int,
  complete: bool,
  text: nullable(str),
});

export const decodeLimitSet: Decoder<LimitSet> = (value, place) =>
  record<{ limit: LimitSet }>({ limit: record<LimitSet>({ minutes: int, applies_from: str }) })(value, place).limit;

export const decodeLessonStopped: Decoder<{ running: boolean }> = (value, place) =>
  record<{ lesson: { running: boolean } }>({ lesson: record<{ running: boolean }>({ running: bool }) })(value, place).lesson;

export const decodeAcknowledged: Decoder<{ pending_count: number }> = (value, place) =>
  record<{ safety: { pending_count: number } }>({ safety: record<{ pending_count: number }>({ pending_count: int }) })(value, place).safety;

export const decodeChallenge: Decoder<DeletionChallenge> = (value, place) =>
  record<{ deletion: DeletionChallenge }>({ deletion: record<DeletionChallenge>({ challenge: str, expires_in_s: int, purge_within_days: int }) })(value, place).deletion;

export const decodeDeletionRequested: Decoder<{ purge_within_days: number }> = (value, place) =>
  record<{ deletion: { state: string; purge_within_days: number } }>({ deletion: record<{ state: string; purge_within_days: number }>({ state: str, purge_within_days: int }) })(value, place).deletion;

export const decodeInvitation: Decoder<Invitation> = (value, place) =>
  record<{ invitation: Invitation }>({ invitation: record<Invitation>({ code: str, expires_in_s: int }) })(value, place).invitation;

export const decodeCsrf: Decoder<{ csrf_token: string }> = record<{ csrf_token: string }>({ csrf_token: str });
export const decodeNothing: Decoder<null> = () => null;
