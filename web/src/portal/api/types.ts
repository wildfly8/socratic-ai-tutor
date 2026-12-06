/**
 * What the portal's API says, as the screens use it. The names are the wire's (`snake_case`): the types mirror `http_portal_routes.py`.
 *
 * Three kinds of person sign in (specs/004-family FAM-D35, FAM-D38): a **guardian** of minors, an **adult** learner (their own account
 * holder) and a **minor** learner, whose own screen is read-only. The screens of the account holder are written once and take the
 * `Subject` they are about: one of a guardian's learners, or the learner's own account.
 */

export type ConsentStatus = 'none' | 'granted' | 'revoked' | 'deleted';
export type Band = 'minor' | 'adult';
export type Role = 'guardian' | Band; // what a session is for
export type SignInKind = 'guardian' | 'learner'; // the two authenticators

/** Whose account a screen is about: one of the guardian's learners, or the signed-in learner's own. */
export type Subject = { kind: 'learner'; id: string } | { kind: 'self' };

export interface Persona {
  kind: string; // `development` for the fake; a vendor's name for a real one
  choices: string[]; // development personas, as labels
}

export interface EnrolmentOptions {
  open: boolean; // false while the deployment admits nothing (FAM-D34)
  bands: string[]; // the admitted age bands
  jurisdictions: string[]; // the admitted jurisdictions
}

export interface SignInOptions {
  guardian: Persona;
  learner: Persona;
  enrolment: EnrolmentOptions;
}

export interface LimitRange {
  min: number;
  max: number;
  default: number;
  step: number;
}

export interface Options {
  scopes: string[];
  min_start_minutes: number;
  purge_days: number;
  ai_notice_version: string;
  limit_minutes: LimitRange | null; // none on a minor's own screen: they set no limit
}

export interface GuardianMe {
  role: 'guardian';
  learner_ids: string[];
  csrf_token: string;
  options: Options;
}

export interface LearnerMe {
  role: Band;
  learner_id: string;
  csrf_token: string;
  options: Options;
}

export type Me = GuardianMe | LearnerMe;

export interface Contact {
  channel: string;
  address: string;
}

export interface Profile {
  nickname: string;
  band: Band;
  jurisdiction: string;
  time_zone: string;
  contact: Contact | null; // an adult's own, and only to them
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

/** A learner as their account holder sees them. */
export interface Learner {
  learner_id: string;
  profile: Profile | null; // none once deletion was requested
  consent: ConsentState;
  limit: LimitState;
  lesson: { running: boolean };
  safety: { pending: string[] };
}

/** A minor's own screen: their nickname, and nothing that is their guardian's. */
export interface OwnMinor {
  role: 'minor';
  learner_id: string;
  nickname: string;
}

export type Own = { role: 'adult'; learner: Learner } | OwnMinor;

export interface Processor {
  entry_hash: string;
  processor: string;
  legal_entity: string;
  region: string;
  purpose: string;
  data_categories: string[];
  retention: string; // empty while the registry states none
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
  title: string;
  paragraphs: string[];
}

export interface Texts {
  ai_notice_version: string;
  draft: boolean; // any text of the catalog is a draft
  texts: Record<string, LegalText>;
}

export interface DatedConcept {
  concept: string;
  day: string; // YYYY-MM-DD, the learner's local day
}

export interface Progress {
  cut_off: number;
  met: DatedConcept[];
  articulated: DatedConcept[];
  understood: string[];
  sessions_completed: number;
  active_minutes: number;
  complete: boolean; // false when a concept was left out for want of a name
  text: string | null;
}

/** What a person declares when they enrol: a band, a jurisdiction and a time zone, never a birth date (FAM-D34). */
export interface AdultEnrolment {
  age_band: 'adult';
  jurisdiction: string;
  time_zone?: string;
  nickname: string;
  channel: string;
  contact: string;
}

export interface HouseholdEnrolment {
  age_band: 'minor';
  jurisdiction: string;
  time_zone?: string;
  nickname: string;
  channel: string;
  guardian_contact: string;
}

export interface NewMinor {
  age_band: 'minor';
  jurisdiction: string;
  time_zone?: string;
  nickname: string;
}

export interface LearnerPatch {
  nickname?: string;
  time_zone?: string;
}

export interface OwnPatch extends LearnerPatch {
  channel?: string;
  contact?: string;
}

export interface DeletionChallenge {
  challenge: string;
  expires_in_s: number;
  purge_within_days: number;
}

export interface Invitation {
  code: string;
  expires_in_s: number;
}

export interface LimitSet {
  minutes: number;
  applies_from: string;
}

/** Everything the screens ask of the server: `PortalApi` is the one implementation, tests use a fake. */
export interface PortalPorts {
  // sessions, enrolment and the texts: the only calls with no session
  signInOptions(): Promise<SignInOptions>;
  signIn(kind: SignInKind, proof: string): Promise<void>;
  redeemInvitation(code: string): Promise<void>;
  enrolAdult(body: AdultEnrolment): Promise<void>;
  enrolHousehold(body: HouseholdEnrolment): Promise<void>;
  texts(): Promise<Texts>;
  signOut(): Promise<void>;
  me(): Promise<Me>;
  // a guardian's learners
  learners(): Promise<Learner[]>;
  createLearner(body: NewMinor): Promise<Learner>;
  learner(id: string): Promise<Learner>;
  updateLearner(id: string, patch: LearnerPatch): Promise<Learner>;
  invite(id: string): Promise<Invitation>;
  stopLesson(id: string): Promise<void>;
  // a learner's own account
  own(): Promise<Own>;
  updateOwn(patch: OwnPatch): Promise<Learner>;
  // what the account holder does, for a guardian's learner and for an adult's own account alike
  account(subject: Subject): Promise<Learner>;
  consentView(subject: Subject): Promise<ConsentView>;
  grantConsent(subject: Subject, body: ConsentBody): Promise<ConsentState>;
  updateConsent(subject: Subject, body: ConsentBody): Promise<ConsentState>;
  revokeConsent(subject: Subject): Promise<ConsentState>;
  setLimit(subject: Subject, minutes: number): Promise<LimitSet>;
  acknowledge(subject: Subject, cause: string): Promise<{ pending_count: number }>;
  requestDeletion(subject: Subject): Promise<DeletionChallenge>;
  confirmDeletion(subject: Subject, challenge: string, typed: string): Promise<{ purge_within_days: number }>;
  progress(subject: Subject): Promise<Progress>;
}
