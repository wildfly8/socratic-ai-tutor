/** What the portal's API says, as the screens use it. The names are the wire's (`snake_case`): the types mirror `http_portal_routes.py`. */

export type ConsentStatus = 'none' | 'granted' | 'revoked' | 'deleted';
export type Language = 'ko' | 'en';

export interface SignInOptions {
  kind: string; // `development` for the fake; a vendor's name for a real one
  choices: string[]; // development personas, as labels
}

export interface Options {
  scopes: string[];
  interests: string[];
  age_bands: number[];
  limit_minutes: { min: number; max: number; step: number };
  class_limit_minutes: { min: number; max: number; step: number }; // the guardian's class minutes (FAM-D28; a marked proposal)
  lesson_minutes: number;
  min_start_minutes: number;
  purge_days: number;
  ai_notice_version: string;
}

export interface Me {
  child_ids: string[];
  csrf_token: string;
  options: Options;
}

export interface Profile {
  nickname: string;
  age_band: number;
  interests: string[];
}

export interface ConsentState {
  status: ConsentStatus;
  scopes: string[];
  reconsent_needed: boolean;
}

export interface LimitState {
  minutes: number; // the setting, from the next day
  today_minutes: number;
  used_minutes: number;
  remaining_minutes: number;
}

/** The child's place in live classes (FAM-2026-12-02): whether they are in one now, and the class minutes beside the lesson minutes. */
export interface GroupState {
  in_class: boolean;
  limit: LimitState;
}

export interface Child {
  child_id: string;
  profile: Profile | null; // none once deletion was requested
  consent: ConsentState;
  limit: LimitState;
  lesson: { running: boolean };
  group: GroupState;
  safety: { pending: string[] };
}

export interface Processor {
  entry_hash: string;
  processor: string;
  legal_entity: string;
  region: string;
  purpose: string;
  data_categories: string[];
  scopes: string[];
}

export interface ConsentOffer {
  ai_notice_version: string;
  scopes: string[];
  processors: Processor[];
}

export interface ConsentView {
  consent: ConsentState;
  offer: ConsentOffer;
}

export interface ConsentBody {
  scopes: string[];
  accepted_disclosure: string[];
  ai_notice_version: string;
  evidence_ref: string;
  research_assent: boolean;
}

export interface LegalText {
  draft: boolean;
  ko: { title: string; paragraphs: string[] };
  en: { title: string; paragraphs: string[] };
}

export interface Texts {
  ai_notice_version: string;
  draft: boolean; // any text of the catalog is a draft
  texts: Record<string, LegalText>;
}

export interface DatedWord {
  word: string;
  day: string; // YYYY-MM-DD, the child's local day
}

export interface Progress {
  language: Language;
  cut_off: number;
  met: DatedWord[];
  recalled: DatedWord[];
  mastered: string[];
  lessons_completed: number;
  active_minutes: number;
  complete: boolean; // false when a word was left out for want of a name
  text: string | null;
}

export interface ProfileBody {
  nickname: string;
  age_band: number;
  interests: string[];
}

export interface ProfilePatch {
  nickname?: string;
  age_band?: number;
  interests?: string[];
}

export interface DeletionChallenge {
  challenge: string;
  expires_in_s: number;
  purge_within_days: number;
}

/** Everything the screens ask of the server: `PortalApi` is the one implementation, tests use a fake. */
export interface PortalPorts {
  signInOptions(): Promise<SignInOptions>;
  signIn(proof: string): Promise<void>;
  signOut(): Promise<void>;
  me(): Promise<Me>;
  texts(): Promise<Texts>;
  children(): Promise<Child[]>;
  createChild(body: ProfileBody): Promise<Child>;
  child(id: string): Promise<Child>;
  updateChild(id: string, patch: ProfilePatch): Promise<Child>;
  consentView(id: string): Promise<ConsentView>;
  grantConsent(id: string, body: ConsentBody): Promise<ConsentState>;
  updateConsent(id: string, body: ConsentBody): Promise<ConsentState>;
  revokeConsent(id: string): Promise<ConsentState>;
  setLimit(id: string, minutes: number): Promise<{ minutes: number; applies_from: string }>;
  setClassLimit(id: string, minutes: number): Promise<{ minutes: number; applies_from: string }>;
  startLesson(id: string): Promise<{ budget_minutes: number }>;
  stopLesson(id: string): Promise<void>;
  acknowledge(id: string, cause: string): Promise<{ pending_count: number }>;
  requestDeletion(id: string): Promise<DeletionChallenge>;
  confirmDeletion(id: string, challenge: string, typed: string): Promise<{ purge_within_days: number }>;
  progress(id: string, language: Language): Promise<Progress>;
}
