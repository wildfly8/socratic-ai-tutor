import { ApiError } from '../../../src/portal/api/client';
import type {
  AdultEnrolment, ConsentBody, ConsentState, ConsentView, DeletionChallenge, HouseholdEnrolment, Invitation, Learner, LearnerPatch, Me, NewMinor, Own, OwnPatch,
  PortalPorts, Progress, SignInKind, SignInOptions, Subject, Texts,
} from '../../../src/portal/api/types';
import type { LocationPort } from '../../../src/portal/location';
import { adultLearner, challenge, consentView, guardianMe, learner, progress, texts } from './data';

const keyOf = (subject: Subject): string => (subject.kind === 'self' ? 'self' : subject.id);

/** A server that the screens talk to: it answers with what a test put in it, and writes down what it was asked. */
export class FakeApi implements PortalPorts {
  calls: string[] = [];
  bodies: unknown[] = [];
  options: SignInOptions = {
    guardian: { kind: 'development', choices: ['alpha', 'beta'] },
    learner: { kind: 'development', choices: ['gamma'] },
    enrolment: { open: true, bands: ['minor', 'adult'], jurisdictions: ['region-a', 'region-b'] },
  };
  identity: Me = guardianMe();
  legal: Texts = texts();
  kids: Learner[] = [learner('c1')];
  self: Learner = adultLearner();
  consent: ConsentView = consentView('none');
  report: Progress = progress();
  deletion: DeletionChallenge = challenge();
  signedIn = false;
  failWith = new Map<string, ApiError>(); // a call (by name) that is refused, until the test removes it
  delay = 0;

  private async run<T>(name: string, body: unknown, value: () => T): Promise<T> {
    this.calls.push(name);
    if (body !== undefined) this.bodies.push(body);
    if (this.delay > 0) await new Promise((resolve) => setTimeout(resolve, this.delay));
    const failure = this.failWith.get(name);
    if (failure !== undefined) throw failure;
    return value();
  }

  private find(subject: Subject): Learner {
    if (subject.kind === 'self') return this.self;
    const found = this.kids.find((kid) => kid.learner_id === subject.id);
    if (found === undefined) throw new ApiError(404, 'not_found', null);
    return found;
  }

  private update(subject: Subject, change: Partial<Learner>): Learner {
    const next = { ...this.find(subject), ...change };
    if (subject.kind === 'self') this.self = next;
    else this.kids = this.kids.map((kid) => (kid.learner_id === subject.id ? next : kid));
    return next;
  }

  signInOptions = (): Promise<SignInOptions> => this.run('signInOptions', undefined, () => this.options);
  signIn = (kind: SignInKind, proof: string): Promise<void> =>
    this.run(`signIn ${kind}`, proof, () => {
      if (!this.options[kind].choices.includes(proof)) throw new ApiError(401, 'sign_in_failed', null);
      this.signedIn = true;
    });
  redeemInvitation = (code: string): Promise<void> =>
    this.run('redeemInvitation', code, () => {
      if (code !== 'good-code') throw new ApiError(401, 'sign_in_failed', null);
      this.signedIn = true;
    });
  enrolAdult = (body: AdultEnrolment): Promise<void> =>
    this.run('enrolAdult', body, () => {
      this.signedIn = true;
    });
  enrolHousehold = (body: HouseholdEnrolment): Promise<void> =>
    this.run('enrolHousehold', body, () => {
      this.signedIn = true;
    });
  signOut = (): Promise<void> =>
    this.run('signOut', undefined, () => {
      this.signedIn = false;
    });
  me = (): Promise<Me> =>
    this.run('me', undefined, () => {
      if (!this.signedIn) throw new ApiError(401, 'unauthenticated', null);
      return this.identity;
    });
  texts = (): Promise<Texts> => this.run('texts', undefined, () => this.legal);
  learners = (): Promise<Learner[]> => this.run('learners', undefined, () => this.kids);
  createLearner = (body: NewMinor): Promise<Learner> =>
    this.run('createLearner', body, () => {
      const created = learner(`c${this.kids.length + 1}`, { profile: { nickname: body.nickname, band: 'minor', jurisdiction: body.jurisdiction, time_zone: body.time_zone ?? '', contact: null } });
      this.kids = [...this.kids, created];
      return created;
    });
  learner = (id: string): Promise<Learner> => this.run(`learner ${id}`, undefined, () => this.find({ kind: 'learner', id }));
  updateLearner = (id: string, patch: LearnerPatch): Promise<Learner> =>
    this.run(`updateLearner ${id}`, patch, () => {
      const current = this.find({ kind: 'learner', id });
      return this.update({ kind: 'learner', id }, { profile: current.profile === null ? null : { ...current.profile, ...patch } });
    });
  invite = (id: string): Promise<Invitation> => this.run(`invite ${id}`, undefined, () => ({ code: 'code-for-test', expires_in_s: 900 }));
  stopLesson = (id: string): Promise<void> =>
    this.run(`stopLesson ${id}`, undefined, () => {
      this.update({ kind: 'learner', id }, { lesson: { running: false } });
    });
  own = (): Promise<Own> => this.run('own', undefined, () => (this.identity.role === 'minor' ? { role: 'minor', learner_id: 'm1', nickname: 'Mina' } : { role: 'adult', learner: this.self }));
  updateOwn = (patch: OwnPatch): Promise<Learner> =>
    this.run('updateOwn', patch, () => {
      const current = this.self;
      return this.update({ kind: 'self' }, { profile: current.profile === null ? null : { ...current.profile, ...(patch.nickname === undefined ? {} : { nickname: patch.nickname }) } });
    });
  account = (subject: Subject): Promise<Learner> => this.run(`account ${keyOf(subject)}`, undefined, () => this.find(subject));
  consentView = (subject: Subject): Promise<ConsentView> => this.run(`consentView ${keyOf(subject)}`, undefined, () => this.consent);
  private set(subject: Subject, state: ConsentState): ConsentState {
    this.consent = { ...this.consent, consent: state };
    this.update(subject, { consent: state });
    return state;
  }
  grantConsent = (subject: Subject, body: ConsentBody): Promise<ConsentState> =>
    this.run(`grantConsent ${keyOf(subject)}`, body, () => this.set(subject, { status: 'granted', scopes: body.scopes, reconsent_needed: false }));
  updateConsent = (subject: Subject, body: ConsentBody): Promise<ConsentState> =>
    this.run(`updateConsent ${keyOf(subject)}`, body, () => this.set(subject, { status: 'granted', scopes: body.scopes, reconsent_needed: false }));
  revokeConsent = (subject: Subject): Promise<ConsentState> => this.run(`revokeConsent ${keyOf(subject)}`, undefined, () => this.set(subject, { status: 'revoked', scopes: [], reconsent_needed: false }));
  setLimit = (subject: Subject, minutes: number): Promise<{ minutes: number; applies_from: string }> =>
    this.run(`setLimit ${keyOf(subject)}`, minutes, () => {
      this.update(subject, { limit: { ...this.find(subject).limit, minutes } });
      return { minutes, applies_from: '2027-01-19' };
    });
  acknowledge = (subject: Subject, cause: string): Promise<{ pending_count: number }> =>
    this.run(`acknowledge ${keyOf(subject)}`, cause, () => {
      const left = this.find(subject).safety.pending.filter((item) => item !== cause);
      this.update(subject, { safety: { pending: left } });
      return { pending_count: left.length };
    });
  requestDeletion = (subject: Subject): Promise<DeletionChallenge> => this.run(`requestDeletion ${keyOf(subject)}`, undefined, () => this.deletion);
  confirmDeletion = (subject: Subject, challengeText: string, typed: string): Promise<{ purge_within_days: number }> =>
    this.run(`confirmDeletion ${keyOf(subject)}`, { challenge: challengeText, typed }, () => {
      this.update(subject, { consent: { status: 'deleted', scopes: [], reconsent_needed: false }, profile: null });
      return { purge_within_days: 7 };
    });
  progress = (subject: Subject): Promise<Progress> => this.run(`progress ${keyOf(subject)}`, undefined, () => this.report);
}

/** An address that a test can read and move, which tells the portal when it changed. */
export function memoryLocation(initial = ''): LocationPort & { hash: string } {
  const listeners = new Set<() => void>();
  const place = {
    hash: initial,
    getHash: () => place.hash,
    setHash: (next: string) => {
      place.hash = next;
      listeners.forEach((listener) => listener());
    },
    subscribe: (listener: () => void) => {
      listeners.add(listener);
      return () => void listeners.delete(listener);
    },
  };
  return place;
}

/** The page's language and title, and the element that the skip link moves the focus to. */
export function fakePage() {
  const focused: string[] = [];
  return {
    documentElement: { lang: '' },
    title: '',
    focused,
    getElementById: (id: string) => ({ focus: () => void focused.push(id) }),
  };
}
