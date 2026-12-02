import { ApiError } from '../../../src/portal/api/client';
import type { Child, ConsentBody, ConsentState, ConsentView, DeletionChallenge, Language, Me, PortalPorts, Progress, ProfileBody, ProfilePatch, SignInOptions, Texts } from '../../../src/portal/api/types';
import type { LocationPort } from '../../../src/portal/location';
import { challenge, child, consentView, me, progress, texts } from './data';

/** A server that the screens talk to: it answers with what a test put in it, and writes down what it was asked. */
export class FakeApi implements PortalPorts {
  calls: string[] = [];
  bodies: unknown[] = [];
  options: SignInOptions = { kind: 'development', choices: ['alpha', 'beta'] };
  account: Me = me();
  legal: Texts = texts();
  kids: Child[] = [child('c1')];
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

  private find(id: string): Child {
    const found = this.kids.find((kid) => kid.child_id === id);
    if (found === undefined) throw new ApiError(404, 'not_found', null);
    return found;
  }

  private update(id: string, change: Partial<Child>): Child {
    const next = { ...this.find(id), ...change };
    this.kids = this.kids.map((kid) => (kid.child_id === id ? next : kid));
    return next;
  }

  signInOptions = (): Promise<SignInOptions> => this.run('signInOptions', undefined, () => this.options);
  signIn = (proof: string): Promise<void> =>
    this.run('signIn', proof, () => {
      if (!this.options.choices.includes(proof)) throw new ApiError(401, 'sign_in_failed', null);
      this.signedIn = true;
    });
  signOut = (): Promise<void> =>
    this.run('signOut', undefined, () => {
      this.signedIn = false;
    });
  me = (): Promise<Me> =>
    this.run('me', undefined, () => {
      if (!this.signedIn) throw new ApiError(401, 'unauthenticated', null);
      return this.account;
    });
  texts = (): Promise<Texts> => this.run('texts', undefined, () => this.legal);
  children = (): Promise<Child[]> => this.run('children', undefined, () => this.kids);
  child = (id: string): Promise<Child> => this.run(`child ${id}`, undefined, () => this.find(id));
  createChild = (body: ProfileBody): Promise<Child> =>
    this.run('createChild', body, () => {
      const created = child(`c${this.kids.length + 1}`, { profile: { nickname: body.nickname, age_band: body.age_band, interests: body.interests } });
      this.kids = [...this.kids, created];
      return created;
    });
  updateChild = (id: string, patch: ProfilePatch): Promise<Child> =>
    this.run(`updateChild ${id}`, patch, () => {
      const current = this.find(id);
      return this.update(id, { profile: { nickname: patch.nickname ?? current.profile?.nickname ?? '', age_band: patch.age_band ?? current.profile?.age_band ?? 5, interests: patch.interests ?? current.profile?.interests ?? [] } });
    });
  consentView = (id: string): Promise<ConsentView> => this.run(`consentView ${id}`, undefined, () => this.consent);
  grantConsent = (id: string, body: ConsentBody): Promise<ConsentState> =>
    this.run(`grantConsent ${id}`, body, () => {
      const state: ConsentState = { status: 'granted', scopes: body.scopes, reconsent_needed: false };
      this.consent = { ...this.consent, consent: state };
      this.update(id, { consent: state });
      return state;
    });
  updateConsent = (id: string, body: ConsentBody): Promise<ConsentState> =>
    this.run(`updateConsent ${id}`, body, () => {
      const state: ConsentState = { status: 'granted', scopes: body.scopes, reconsent_needed: false };
      this.consent = { ...this.consent, consent: state };
      this.update(id, { consent: state });
      return state;
    });
  revokeConsent = (id: string): Promise<ConsentState> =>
    this.run(`revokeConsent ${id}`, undefined, () => {
      const state: ConsentState = { status: 'revoked', scopes: [], reconsent_needed: false };
      this.consent = { ...this.consent, consent: state };
      this.update(id, { consent: state });
      return state;
    });
  setLimit = (id: string, minutes: number): Promise<{ minutes: number; applies_from: string }> =>
    this.run(`setLimit ${id}`, minutes, () => {
      this.update(id, { limit: { ...this.find(id).limit, minutes } });
      return { minutes, applies_from: '2027-01-19' };
    });
  setClassLimit = (id: string, minutes: number): Promise<{ minutes: number; applies_from: string }> =>
    this.run(`setClassLimit ${id}`, minutes, () => {
      this.update(id, { group: { ...this.find(id).group, limit: { ...this.find(id).group.limit, minutes } } });
      return { minutes, applies_from: '2027-01-19' };
    });
  startLesson = (id: string): Promise<{ budget_minutes: number }> =>
    this.run(`startLesson ${id}`, undefined, () => {
      this.update(id, { lesson: { running: true } });
      return { budget_minutes: 12 };
    });
  stopLesson = (id: string): Promise<void> =>
    this.run(`stopLesson ${id}`, undefined, () => {
      this.update(id, { lesson: { running: false } });
    });
  acknowledge = (id: string, cause: string): Promise<{ pending_count: number }> =>
    this.run(`acknowledge ${id}`, cause, () => {
      const left = this.find(id).safety.pending.filter((item) => item !== cause);
      this.update(id, { safety: { pending: left } });
      return { pending_count: left.length };
    });
  requestDeletion = (id: string): Promise<DeletionChallenge> => this.run(`requestDeletion ${id}`, undefined, () => this.deletion);
  confirmDeletion = (id: string, challengeText: string, typed: string): Promise<{ purge_within_days: number }> =>
    this.run(`confirmDeletion ${id}`, { challenge: challengeText, typed }, () => {
      this.update(id, { consent: { status: 'deleted', scopes: [], reconsent_needed: false }, profile: null });
      return { purge_within_days: 7 };
    });
  progress = (id: string, language: Language): Promise<Progress> => this.run(`progress ${id} ${language}`, undefined, () => this.report);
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
