/**
 * The portal's one connection to the network: the API of its own server, by relative addresses, with the browser's own cookies.
 *
 * The session and the CSRF token are cookies that script cannot read (`HttpOnly`, `__Host-`): the page holds the token that the
 * sign-in and `GET /api/me` hand over in memory, sends it as `X-CSRF-Token` with every change, and, when the server says it does
 * not fit (a session that was renewed in another tab), asks `GET /api/me` for the one that does and sends the request once more.
 * Nothing is stored and nothing is logged: what an answer holds is a learner's profile.
 */

import {
  DecodeError,
  decodeAcknowledged,
  decodeChallenge,
  decodeConsentDone,
  decodeConsentView,
  decodeCsrf,
  decodeDeletionRequested,
  decodeInvitation,
  decodeLearner,
  decodeLearners,
  decodeLessonStopped,
  decodeLimitSet,
  decodeMe,
  decodeNothing,
  decodeOwn,
  decodeProgress,
  decodeSignInOptions,
  decodeTexts,
  type Decoder,
} from './decode';
import type {
  AdultEnrolment,
  ConsentBody,
  ConsentState,
  ConsentView,
  DeletionChallenge,
  HouseholdEnrolment,
  Invitation,
  Learner,
  LearnerPatch,
  LimitSet,
  Me,
  NewMinor,
  Own,
  OwnPatch,
  PortalPorts,
  Progress,
  SignInKind,
  SignInOptions,
  Subject,
  Texts,
} from './types';

export class ApiError extends Error {
  readonly status: number; // 0: the server could not be reached
  readonly code: string; // `network` when it could not be; else the server's `error`
  readonly detail: string | null; // a plain state or a field name, from a closed set that the server owns
  constructor(status: number, code: string, detail: string | null) {
    super(code);
    this.name = 'ApiError';
    this.status = status;
    this.code = code;
    this.detail = detail;
  }
}

export type Send = (address: string, init: RequestInit) => Promise<Response>;

/** The browser's own `fetch`: the only place in the portal that reaches the network. */
export const browserSend: Send = (address, init) => fetch(address, init);

const SHORT = 100; // a code or a detail is a short word; anything longer is not one of the server's

/** The routes that open a session or enrol: a refusal there is a person who could not sign in, not a session that ended. */
const OPENING_A_SESSION: ReadonlySet<string> = new Set(['/api/session', '/api/self/session', '/api/self/session/invitation', '/api/enrol/adult', '/api/enrol/household']);

function shortText(value: unknown): string | null {
  return typeof value === 'string' && value.length > 0 && value.length <= SHORT ? value : null;
}

/** The answer's JSON, or null for a body that is none. */
async function readJson(response: Response): Promise<unknown> {
  try {
    return await response.json();
  } catch {
    return null;
  }
}

export function errorOf(status: number, body: unknown): ApiError {
  const fields = typeof body === 'object' && body !== null && !Array.isArray(body) ? (body as Record<string, unknown>) : {};
  return new ApiError(status, shortText(fields['error']) ?? (status >= 500 ? 'server_error' : 'unknown'), shortText(fields['detail']));
}

const learnerOf = (id: string): Subject => ({ kind: 'learner', id });

/** The answer to a change of an adult's own profile: their account as `GET /api/self` gives it. */
const decodeLearnerOfAdult: Decoder<Learner> = (value, place) => {
  const own = decodeOwn(value, place);
  if (own.role !== 'adult') throw new DecodeError(place);
  return own.learner;
};


export class PortalApi implements PortalPorts {
  private token: string | null = null;
  private readonly send: Send;
  private readonly onUnauthenticated: () => void;

  constructor(send: Send, onUnauthenticated: () => void = () => undefined) {
    this.send = send;
    this.onUnauthenticated = onUnauthenticated;
  }

  private async call<T>(method: string, path: string, decode: Decoder<T>, body?: unknown, again = true): Promise<T> {
    const headers: Record<string, string> = { Accept: 'application/json' };
    if (body !== undefined) headers['Content-Type'] = 'application/json';
    if (method !== 'GET' && this.token !== null) headers['X-CSRF-Token'] = this.token;
    let response: Response;
    try {
      response = await this.send(path, {
        method,
        headers,
        body: body === undefined ? null : JSON.stringify(body),
        credentials: 'same-origin',
        cache: 'no-store',
        redirect: 'error',
        referrerPolicy: 'no-referrer',
      });
    } catch {
      throw new ApiError(0, 'network', null);
    }
    const answer = await readJson(response);
    if (response.ok) return decode(answer, 'answer');
    const error = errorOf(response.status, answer);
    if (error.status === 401 && !OPENING_A_SESSION.has(path)) this.onUnauthenticated();
    if (error.status === 403 && error.code === 'csrf' && again) {
      await this.me(); // the token that fits this session
      return this.call(method, path, decode, body, false);
    }
    throw error;
  }

  /** The address of a route that exists for a guardian's learner and for a learner's own account: the same actions under two prefixes. */
  private at(subject: Subject, rest = ''): string {
    return subject.kind === 'self' ? `/api/self${rest}` : `/api/learners/${encodeURIComponent(subject.id)}${rest}`;
  }

  private async opened(path: string, body: unknown): Promise<void> {
    this.token = (await this.call('POST', path, decodeCsrf, body)).csrf_token;
  }

  // --- sessions, enrolment and the texts: the calls that need no session ---------------------------------------------------------

  signInOptions(): Promise<SignInOptions> {
    return this.call('GET', '/api/session/options', decodeSignInOptions);
  }

  signIn(kind: SignInKind, proof: string): Promise<void> {
    return this.opened(kind === 'guardian' ? '/api/session' : '/api/self/session', { proof });
  }

  redeemInvitation(code: string): Promise<void> {
    return this.opened('/api/self/session/invitation', { code });
  }

  enrolAdult(body: AdultEnrolment): Promise<void> {
    return this.opened('/api/enrol/adult', body);
  }

  enrolHousehold(body: HouseholdEnrolment): Promise<void> {
    return this.opened('/api/enrol/household', body);
  }

  async signOut(): Promise<void> {
    try {
      await this.call('DELETE', '/api/session', decodeNothing);
    } finally {
      this.token = null; // whatever the server said, this page has no session now
    }
  }

  async me(): Promise<Me> {
    const me = await this.call('GET', '/api/me', decodeMe);
    this.token = me.csrf_token;
    return me;
  }

  texts(): Promise<Texts> {
    return this.call('GET', '/api/texts', decodeTexts);
  }

  // --- a guardian's learners ----------------------------------------------------------------------------------------------------

  learners(): Promise<Learner[]> {
    return this.call('GET', '/api/learners', decodeLearners);
  }

  createLearner(body: NewMinor): Promise<Learner> {
    return this.call('POST', '/api/learners', decodeLearner, body);
  }

  learner(id: string): Promise<Learner> {
    return this.call('GET', this.at(learnerOf(id)), decodeLearner);
  }

  updateLearner(id: string, patch: LearnerPatch): Promise<Learner> {
    return this.call('PATCH', this.at(learnerOf(id)), decodeLearner, patch);
  }

  invite(id: string): Promise<Invitation> {
    return this.call('POST', this.at(learnerOf(id), '/invitation'), decodeInvitation);
  }

  async stopLesson(id: string): Promise<void> {
    await this.call('DELETE', this.at(learnerOf(id), '/lesson'), decodeLessonStopped);
  }

  // --- a learner's own account -------------------------------------------------------------------------------------------------

  own(): Promise<Own> {
    return this.call('GET', '/api/self', decodeOwn);
  }

  updateOwn(patch: OwnPatch): Promise<Learner> {
    return this.call('PATCH', '/api/self', decodeLearnerOfAdult, patch);
  }

  // --- what the account holder does -------------------------------------------------------------------------------------------

  async account(subject: Subject): Promise<Learner> {
    if (subject.kind === 'learner') return this.learner(subject.id);
    const own = await this.own();
    if (own.role !== 'adult') throw new ApiError(403, 'refused', 'not_allowed'); // a minor's own screen holds no account to act on
    return own.learner;
  }

  consentView(subject: Subject): Promise<ConsentView> {
    return this.call('GET', this.at(subject, '/consent'), decodeConsentView);
  }

  grantConsent(subject: Subject, body: ConsentBody): Promise<ConsentState> {
    return this.call('POST', this.at(subject, '/consent'), decodeConsentDone, body);
  }

  updateConsent(subject: Subject, body: ConsentBody): Promise<ConsentState> {
    return this.call('PUT', this.at(subject, '/consent'), decodeConsentDone, body);
  }

  revokeConsent(subject: Subject): Promise<ConsentState> {
    return this.call('DELETE', this.at(subject, '/consent'), decodeConsentDone);
  }

  setLimit(subject: Subject, minutes: number): Promise<LimitSet> {
    return this.call('PUT', this.at(subject, '/limit'), decodeLimitSet, { minutes });
  }

  acknowledge(subject: Subject, cause: string): Promise<{ pending_count: number }> {
    return this.call('POST', this.at(subject, '/safety/acknowledgement'), decodeAcknowledged, { cause });
  }

  requestDeletion(subject: Subject): Promise<DeletionChallenge> {
    return this.call('POST', this.at(subject, '/deletion'), decodeChallenge);
  }

  async confirmDeletion(subject: Subject, challenge: string, typed: string): Promise<{ purge_within_days: number }> {
    const { purge_within_days } = await this.call('POST', this.at(subject, '/deletion/confirm'), decodeDeletionRequested, { challenge, typed });
    return { purge_within_days };
  }

  progress(subject: Subject): Promise<Progress> {
    return this.call('GET', this.at(subject, '/progress'), decodeProgress);
  }
}
