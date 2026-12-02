/**
 * Decoders for what the portal's API answers. A decoder is total: every input gives a value or a `DecodeError` that names the place
 * in the shape and never quotes the input (an answer holds a child's nickname; it must not end up in a message).
 */

import type {
  Child,
  ConsentOffer,
  ConsentState,
  ConsentView,
  DatedWord,
  DeletionChallenge,
  GroupState,
  LegalText,
  LimitState,
  Me,
  Options,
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

export const list =
  <T>(inner: Decoder<T>): Decoder<T[]> =>
  (value, place) =>
    Array.isArray(value) ? value.map((item, index) => inner(item, `${place}[${index}]`)) : fail(place);

export const oneOf =
  <T extends string>(...allowed: readonly T[]): Decoder<T> =>
  (value, place) =>
    typeof value === 'string' && (allowed as readonly string[]).includes(value) ? (value as T) : fail(place);

/** A record with exactly the keys of `shape` (more keys are not an error: the server may say more than the screens use). */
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

const language = oneOf('ko', 'en');
const status = oneOf('none', 'granted', 'revoked', 'deleted');

export const decodeSignInOptions: Decoder<SignInOptions> = record<SignInOptions>({ kind: str, choices: list(str) });

const options: Decoder<Options> = record<Options>({
  scopes: list(str),
  interests: list(str),
  age_bands: list(int),
  limit_minutes: record<Options['limit_minutes']>({ min: int, max: int, step: int }),
  class_limit_minutes: record<Options['class_limit_minutes']>({ min: int, max: int, step: int }),
  lesson_minutes: int,
  min_start_minutes: int,
  purge_days: int,
  ai_notice_version: str,
});

export const decodeMe: Decoder<Me> = record<Me>({ child_ids: list(str), csrf_token: str, options });

const profile: Decoder<Profile> = record<Profile>({ nickname: str, age_band: int, interests: list(str) });
const consentState: Decoder<ConsentState> = record<ConsentState>({ status, scopes: list(str), reconsent_needed: bool });
const limitState: Decoder<LimitState> = record<LimitState>({ minutes: int, today_minutes: int, used_minutes: int, remaining_minutes: int });

const groupState: Decoder<GroupState> = record<GroupState>({ in_class: bool, limit: limitState });

export const decodeChild: Decoder<Child> = record<Child>({
  child_id: str,
  profile: nullable(profile),
  consent: consentState,
  limit: limitState,
  lesson: record<Child['lesson']>({ running: bool }),
  group: groupState,
  safety: record<Child['safety']>({ pending: list(str) }),
});

export const decodeChildren: Decoder<Child[]> = (value, place) => record<{ children: Child[] }>({ children: list(decodeChild) })(value, place).children;

const processor: Decoder<Processor> = record<Processor>({
  entry_hash: str,
  processor: str,
  legal_entity: str,
  region: str,
  purpose: str,
  data_categories: list(str),
  scopes: list(str),
});
const offer: Decoder<ConsentOffer> = record<ConsentOffer>({ ai_notice_version: str, scopes: list(str), processors: list(processor) });
export const decodeConsentView: Decoder<ConsentView> = record<ConsentView>({ consent: consentState, offer });
export const decodeConsentDone: Decoder<ConsentState> = (value, place) => record<{ consent: ConsentState }>({ consent: consentState })(value, place).consent;

const body = record<LegalText['ko']>({ title: str, paragraphs: list(str) });
const legalText: Decoder<LegalText> = record<LegalText>({ draft: bool, ko: body, en: body });
export const decodeTexts: Decoder<Texts> = record<Texts>({ ai_notice_version: str, draft: bool, texts: dictionary(legalText) });

const dated: Decoder<DatedWord> = record<DatedWord>({ word: str, day: str });
export const decodeProgress: Decoder<Progress> = record<Progress>({
  language,
  cut_off: int,
  met: list(dated),
  recalled: list(dated),
  mastered: list(str),
  lessons_completed: int,
  active_minutes: int,
  complete: bool,
  text: nullable(str),
});

export const decodeLimitSet: Decoder<{ minutes: number; applies_from: string }> = (value, place) =>
  record<{ limit: { minutes: number; applies_from: string } }>({ limit: record<{ minutes: number; applies_from: string }>({ minutes: int, applies_from: str }) })(value, place).limit;

export const decodeClassLimitSet: Decoder<{ minutes: number; applies_from: string }> = (value, place) =>
  record<{ class_limit: { minutes: number; applies_from: string } }>({
    class_limit: record<{ minutes: number; applies_from: string }>({ minutes: int, applies_from: str }),
  })(value, place).class_limit;

export const decodeLessonStarted: Decoder<{ budget_minutes: number }> = (value, place) =>
  record<{ lesson: { running: boolean; budget_minutes: number } }>({ lesson: record<{ running: boolean; budget_minutes: number }>({ running: bool, budget_minutes: int }) })(value, place).lesson;

export const decodeLessonStopped: Decoder<{ running: boolean }> = (value, place) =>
  record<{ lesson: { running: boolean } }>({ lesson: record<{ running: boolean }>({ running: bool }) })(value, place).lesson;

export const decodeAcknowledged: Decoder<{ pending_count: number }> = (value, place) =>
  record<{ safety: { pending_count: number } }>({ safety: record<{ pending_count: number }>({ pending_count: int }) })(value, place).safety;

export const decodeChallenge: Decoder<DeletionChallenge> = (value, place) =>
  record<{ deletion: DeletionChallenge }>({ deletion: record<DeletionChallenge>({ challenge: str, expires_in_s: int, purge_within_days: int }) })(value, place).deletion;

export const decodeDeletionRequested: Decoder<{ purge_within_days: number }> = (value, place) =>
  record<{ deletion: { state: string; purge_within_days: number } }>({ deletion: record<{ state: string; purge_within_days: number }>({ state: str, purge_within_days: int }) })(value, place).deletion;

export const decodeCsrf: Decoder<{ csrf_token: string }> = record<{ csrf_token: string }>({ csrf_token: str });
export const decodeNothing: Decoder<null> = () => null;
