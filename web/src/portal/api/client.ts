/**
 * The portal's one connection to the network: the API of its own server, by relative addresses, with the browser's own cookies.
 *
 * The session and the CSRF token are cookies that script cannot read (`HttpOnly`, `__Host-`): the page holds the token that the
 * sign-in and `GET /api/me` hand over in memory, sends it as `X-CSRF-Token` with every change, and, when the server says it does
 * not fit (a session that was renewed in another tab), asks `GET /api/me` for the one that does and sends the request once more.
 * Nothing is stored and nothing is logged: what an answer holds is a child's profile.
 */

import {
  decodeAcknowledged,
  decodeChallenge,
  decodeChild,
  decodeChildren,
  decodeConsentDone,
  decodeConsentView,
  decodeCsrf,
  decodeDeletionRequested,
  decodeLessonStarted,
  decodeLessonStopped,
  decodeClassLimitSet,
  decodeLimitSet,
  decodeMe,
  decodeNothing,
  decodeProgress,
  decodeSignInOptions,
  decodeTexts,
  type Decoder,
} from './decode';
import type {
  Child,
  ConsentBody,
  ConsentState,
  ConsentView,
  DeletionChallenge,
  Language,
  Me,
  PortalPorts,
  Progress,
  ProfileBody,
  ProfilePatch,
  SignInOptions,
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
    if (error.status === 401 && path !== '/api/session') this.onUnauthenticated();
    if (error.status === 403 && error.code === 'csrf' && again) {
      await this.me(); // the token that fits this session
      return this.call(method, path, decode, body, false);
    }
    throw error;
  }

  private at(id: string, rest = ''): string {
    return `/api/children/${encodeURIComponent(id)}${rest}`;
  }

  signInOptions(): Promise<SignInOptions> {
    return this.call('GET', '/api/session/options', decodeSignInOptions);
  }

  async signIn(proof: string): Promise<void> {
    this.token = (await this.call('POST', '/api/session', decodeCsrf, { proof })).csrf_token;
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

  children(): Promise<Child[]> {
    return this.call('GET', '/api/children', decodeChildren);
  }

  createChild(body: ProfileBody): Promise<Child> {
    return this.call('POST', '/api/children', decodeChild, body);
  }

  child(id: string): Promise<Child> {
    return this.call('GET', this.at(id), decodeChild);
  }

  updateChild(id: string, patch: ProfilePatch): Promise<Child> {
    return this.call('PATCH', this.at(id), decodeChild, patch);
  }

  consentView(id: string): Promise<ConsentView> {
    return this.call('GET', this.at(id, '/consent'), decodeConsentView);
  }

  grantConsent(id: string, body: ConsentBody): Promise<ConsentState> {
    return this.call('POST', this.at(id, '/consent'), decodeConsentDone, body);
  }

  updateConsent(id: string, body: ConsentBody): Promise<ConsentState> {
    return this.call('PUT', this.at(id, '/consent'), decodeConsentDone, body);
  }

  revokeConsent(id: string): Promise<ConsentState> {
    return this.call('DELETE', this.at(id, '/consent'), decodeConsentDone);
  }

  setLimit(id: string, minutes: number): Promise<{ minutes: number; applies_from: string }> {
    return this.call('PUT', this.at(id, '/limit'), decodeLimitSet, { minutes });
  }

  setClassLimit(id: string, minutes: number): Promise<{ minutes: number; applies_from: string }> {
    return this.call('PUT', this.at(id, '/class-limit'), decodeClassLimitSet, { minutes });
  }

  async startLesson(id: string): Promise<{ budget_minutes: number }> {
    const { budget_minutes } = await this.call('POST', this.at(id, '/lesson'), decodeLessonStarted);
    return { budget_minutes };
  }

  async stopLesson(id: string): Promise<void> {
    await this.call('DELETE', this.at(id, '/lesson'), decodeLessonStopped);
  }

  acknowledge(id: string, cause: string): Promise<{ pending_count: number }> {
    return this.call('POST', this.at(id, '/safety/acknowledgement'), decodeAcknowledged, { cause });
  }

  requestDeletion(id: string): Promise<DeletionChallenge> {
    return this.call('POST', this.at(id, '/deletion'), decodeChallenge);
  }

  async confirmDeletion(id: string, challenge: string, typed: string): Promise<{ purge_within_days: number }> {
    const { purge_within_days } = await this.call('POST', this.at(id, '/deletion/confirm'), decodeDeletionRequested, { challenge, typed });
    return { purge_within_days };
  }

  progress(id: string, language: Language): Promise<Progress> {
    return this.call('GET', this.at(id, `/progress?lang=${language}`), decodeProgress);
  }
}
