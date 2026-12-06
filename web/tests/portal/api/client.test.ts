import { describe, expect, it, vi } from 'vitest';
import { ApiError, PortalApi, browserSend, errorOf, type Send } from '../../../src/portal/api/client';
import { DecodeError } from '../../../src/portal/api/decode';
import { adultLearner, challenge, consentView, guardianMe, learner, progress, texts } from '../support/data';

interface Sent {
  address: string;
  init: RequestInit;
}

/** A browser that answers from a script and writes down what it was asked. */
function script(...answers: (Response | Error)[]): { send: Send; sent: Sent[] } {
  const sent: Sent[] = [];
  const queue = [...answers];
  const send: Send = (address, init) => {
    sent.push({ address, init });
    const next = queue.shift() ?? new Response('{}', { status: 200 });
    return next instanceof Error ? Promise.reject(next) : Promise.resolve(next);
  };
  return { send, sent };
}
const json = (body: unknown, status = 200): Response => new Response(JSON.stringify(body), { status, headers: { 'content-type': 'application/json' } });
const header = (sent: Sent | undefined, name: string): string | undefined => (sent?.init.headers as Record<string, string> | undefined)?.[name];

describe('what the portal sends', () => {
  it('asks its own server by a relative address, with the browsers own cookies, and keeps nothing in a cache', async () => {
    const { send, sent } = script(json(guardianMe()));
    await new PortalApi(send).me();
    expect(sent).toHaveLength(1);
    expect(sent[0]?.address).toBe('/api/me');
    expect(sent[0]?.init).toMatchObject({ method: 'GET', credentials: 'same-origin', cache: 'no-store', redirect: 'error', referrerPolicy: 'no-referrer', body: null });
    expect(header(sent[0], 'Accept')).toBe('application/json');
    expect(header(sent[0], 'Content-Type')).toBeUndefined();
    expect(header(sent[0], 'X-CSRF-Token')).toBeUndefined();
  });
  it('sends JSON with a body and the token with every change once it has one', async () => {
    const { send, sent } = script(json({ csrf_token: 'tok-1' }), json({ learners: [] }), json(learner('c1'), 201));
    const api = new PortalApi(send);
    await api.signIn('guardian', 'alpha');
    expect(JSON.parse(String(sent[0]?.init.body))).toEqual({ proof: 'alpha' });
    expect(header(sent[0], 'Content-Type')).toBe('application/json');
    expect(header(sent[0], 'X-CSRF-Token')).toBeUndefined(); // there is no session yet
    await api.learners();
    expect(header(sent[1], 'X-CSRF-Token')).toBeUndefined(); // a read needs none
    await api.createLearner({ age_band: 'minor', jurisdiction: 'region-a', nickname: 'Bori' });
    expect(header(sent[2], 'X-CSRF-Token')).toBe('tok-1');
    expect(sent[2]?.init.method).toBe('POST');
    expect(JSON.parse(String(sent[2]?.init.body))).toEqual({ age_band: 'minor', jurisdiction: 'region-a', nickname: 'Bori' });
  });
  it('takes the token that /api/me hands over when the page was reloaded into a session', async () => {
    const { send, sent } = script(json(guardianMe({ csrf_token: 'tok-9' })), json({ lesson: { running: false } }));
    const api = new PortalApi(send);
    await api.me();
    await api.stopLesson('c1');
    expect(header(sent[1], 'X-CSRF-Token')).toBe('tok-9');
  });
  it('sends nothing with a change that has no body, and no Content-Type', async () => {
    const { send, sent } = script(json(guardianMe()), json({ lesson: { running: false } }));
    const api = new PortalApi(send);
    await api.me();
    await api.stopLesson('c1');
    expect(sent[1]?.init.body).toBeNull();
    expect(header(sent[1], 'Content-Type')).toBeUndefined();
    expect(header(sent[1], 'X-CSRF-Token')).toBe('token-1');
  });
  it('makes the address of each call as the server has it', async () => {
    const calls: [string, string, unknown?][] = [];
    const send: Send = (address, init) => {
      calls.push(init.body === null ? [String(init.method), address] : [String(init.method), address, JSON.parse(String(init.body))]);
      return Promise.resolve(json({}));
    };
    const api = new PortalApi(send);
    const attempt = async (run: () => Promise<unknown>): Promise<void> => {
      try {
        await run();
      } catch {
        /* the empty answer is not a shape: only the request is under test */
      }
    };
    const B = { scopes: ['core'], accepted_disclosure: ['h'], ai_notice_version: 'v', evidence_ref: 'f', research_assent: false };
    await attempt(() => api.signInOptions());
    await attempt(() => api.texts());
    await attempt(() => api.learner('c1'));
    await attempt(() => api.updateLearner('c1', { nickname: 'Dal' }));
    await attempt(() => api.invite('c1'));
    await attempt(() => api.stopLesson('c1'));
    await attempt(() => api.own());
    await attempt(() => api.updateOwn({ nickname: 'Dana' }));
    await attempt(() => api.consentView({ kind: 'learner', id: 'c1' }));
    await attempt(() => api.consentView({ kind: 'self' }));
    await attempt(() => api.grantConsent({ kind: 'learner', id: 'c1' }, B));
    await attempt(() => api.updateConsent({ kind: 'self' }, B));
    await attempt(() => api.revokeConsent({ kind: 'self' }));
    await attempt(() => api.setLimit({ kind: 'learner', id: 'c1' }, 25));
    await attempt(() => api.acknowledge({ kind: 'self' }, 'event-1'));
    await attempt(() => api.requestDeletion({ kind: 'learner', id: 'c1' }));
    await attempt(() => api.confirmDeletion({ kind: 'self' }, 'ch', 'Dana'));
    await attempt(() => api.progress({ kind: 'learner', id: 'c1' }));
    await attempt(() => api.progress({ kind: 'self' }));
    await attempt(() => api.signOut());
    expect(calls).toEqual([
      ['GET', '/api/session/options'],
      ['GET', '/api/texts'],
      ['GET', '/api/learners/c1'],
      ['PATCH', '/api/learners/c1', { nickname: 'Dal' }],
      ['POST', '/api/learners/c1/invitation'],
      ['DELETE', '/api/learners/c1/lesson'],
      ['GET', '/api/self'],
      ['PATCH', '/api/self', { nickname: 'Dana' }],
      ['GET', '/api/learners/c1/consent'],
      ['GET', '/api/self/consent'],
      ['POST', '/api/learners/c1/consent', B],
      ['PUT', '/api/self/consent', B],
      ['DELETE', '/api/self/consent'],
      ['PUT', '/api/learners/c1/limit', { minutes: 25 }],
      ['POST', '/api/self/safety/acknowledgement', { cause: 'event-1' }],
      ['POST', '/api/learners/c1/deletion'],
      ['POST', '/api/self/deletion/confirm', { challenge: 'ch', typed: 'Dana' }],
      ['GET', '/api/learners/c1/progress'],
      ['GET', '/api/self/progress'],
      ['DELETE', '/api/session'],
    ]);
  });
  it('opens each kind of session at its own address', async () => {
    const calls: string[] = [];
    const send: Send = (address, init) => {
      calls.push(`${String(init.method)} ${address} ${String(init.body)}`);
      return Promise.resolve(json({ csrf_token: 't' }, 201));
    };
    const api = new PortalApi(send);
    await api.signIn('guardian', 'a');
    await api.signIn('learner', 'b');
    await api.redeemInvitation('code-1');
    await api.enrolAdult({ age_band: 'adult', jurisdiction: 'region-a', nickname: 'Dana', channel: 'email', contact: 'dana@example.invalid' });
    await api.enrolHousehold({ age_band: 'minor', jurisdiction: 'region-a', nickname: 'Bori', channel: 'email', guardian_contact: 'g@example.invalid' });
    expect(calls.map((call) => call.split(' ').slice(0, 2).join(' '))).toEqual([
      'POST /api/session',
      'POST /api/self/session',
      'POST /api/self/session/invitation',
      'POST /api/enrol/adult',
      'POST /api/enrol/household',
    ]);
  });
  it('writes an id into an address safely', async () => {
    const { send, sent } = script(json(learner()));
    await new PortalApi(send).learner('a b/../c?x=1#y');
    expect(sent[0]?.address).toBe('/api/learners/a%20b%2F..%2Fc%3Fx%3D1%23y');
  });
  it('decodes each answer to the shape that its screen uses', async () => {
    const { send } = script(
      json(texts()),
      json({ learners: [learner('c1')] }),
      json(consentView('none')),
      json({ consent: { status: 'granted', scopes: ['core'], reconsent_needed: false } }),
      json({ limit: { minutes: 15, applies_from: '2027-01-19' } }),
      json({ lesson: { running: false } }),
      json({ safety: { pending_count: 0 } }),
      json({ deletion: challenge() }),
      json({ deletion: { state: 'requested', purge_within_days: 7 } }),
      json(progress()),
    );
    const api = new PortalApi(send);
    expect((await api.texts()).draft).toBe(true);
    expect((await api.learners())[0]?.learner_id).toBe('c1');
    expect((await api.consentView({ kind: 'learner', id: 'c1' })).offer.scopes).toContain('core');
    expect((await api.grantConsent({ kind: 'learner', id: 'c1' }, { scopes: ['core'], accepted_disclosure: [], ai_notice_version: 'v', evidence_ref: 'f', research_assent: false })).status).toBe('granted');
    expect(await api.setLimit({ kind: 'learner', id: 'c1' }, 15)).toEqual({ minutes: 15, applies_from: '2027-01-19' });
    await api.stopLesson('c1');
    expect(await api.acknowledge({ kind: 'learner', id: 'c1' }, 'e')).toEqual({ pending_count: 0 });
    expect((await api.requestDeletion({ kind: 'learner', id: 'c1' })).purge_within_days).toBe(7);
    expect(await api.confirmDeletion({ kind: 'learner', id: 'c1' }, 'c', 't')).toEqual({ purge_within_days: 7 });
    expect((await api.progress({ kind: 'learner', id: 'c1' })).sessions_completed).toBe(2);
  });
});

describe('what the portal makes of a refusal', () => {
  it('reads the code and the plain state out of the servers answer', async () => {
    const { send } = script(json({ error: 'refused', detail: 'consent_needed' }, 409));
    await expect(new PortalApi(send).invite('c1')).rejects.toMatchObject({ name: 'ApiError', status: 409, code: 'refused', detail: 'consent_needed' });
  });
  it('is a server error for a 5xx that says nothing usable, and unknown for another status', async () => {
    expect(errorOf(500, null)).toMatchObject({ status: 500, code: 'server_error', detail: null });
    expect(errorOf(502, 'bad gateway')).toMatchObject({ code: 'server_error' });
    expect(errorOf(404, null)).toMatchObject({ status: 404, code: 'unknown' });
    expect(errorOf(418, [])).toMatchObject({ code: 'unknown' });
  });
  it('takes a code or a detail only if it is a short word, and never what a body says in a long text', () => {
    expect(errorOf(409, { error: 'x'.repeat(101), detail: 'y'.repeat(101) })).toMatchObject({ code: 'unknown', detail: null });
    expect(errorOf(409, { error: 'x'.repeat(100), detail: 'y'.repeat(100) })).toMatchObject({ code: 'x'.repeat(100), detail: 'y'.repeat(100) });
    expect(errorOf(409, { error: '', detail: '' })).toMatchObject({ code: 'unknown', detail: null });
    expect(errorOf(409, { error: 5, detail: { a: 1 } })).toMatchObject({ code: 'unknown', detail: null });
  });
  it('treats an answer that is not JSON as no body', async () => {
    const { send } = script(new Response('<html>oops</html>', { status: 502 }), new Response('', { status: 404 }));
    const api = new PortalApi(send);
    await expect(api.learners()).rejects.toMatchObject({ status: 502, code: 'server_error' });
    await expect(api.learners()).rejects.toMatchObject({ status: 404, code: 'unknown' });
  });
  it('is the network when the browser could not reach the server, without its message', async () => {
    const { send } = script(new TypeError('Failed to fetch https://secret.example/?nickname=Bori'));
    const error = await new PortalApi(send).learners().catch((reason: unknown) => reason);
    expect(error).toBeInstanceOf(ApiError);
    expect(error).toMatchObject({ status: 0, code: 'network', detail: null });
    expect(JSON.stringify(error)).not.toContain('secret');
    expect((error as Error).message).toBe('network');
  });
  it('fails with a DecodeError when the answer is not the shape that was promised', async () => {
    const { send } = script(json({ learners: 'many' }));
    await expect(new PortalApi(send).learners()).rejects.toBeInstanceOf(DecodeError);
  });
  it('is the answer to a 200 that is not JSON a DecodeError and not a crash', async () => {
    const { send } = script(new Response('not json', { status: 200 }));
    await expect(new PortalApi(send).learners()).rejects.toBeInstanceOf(DecodeError);
  });
});

describe('the session', () => {
  it('tells the page when the session is over, on any call but one that opens a session', async () => {
    const over = vi.fn();
    const { send } = script(json({ error: 'unauthenticated' }, 401), json({ error: 'sign_in_failed' }, 401));
    const api = new PortalApi(send, over);
    await expect(api.learners()).rejects.toMatchObject({ status: 401 });
    expect(over).toHaveBeenCalledTimes(1);
    await expect(api.signIn('guardian', 'nobody')).rejects.toMatchObject({ code: 'sign_in_failed' });
    expect(over).toHaveBeenCalledTimes(1); // a failed sign-in is not a session that ended
  });
  it('asks for the token that fits when the server says it does not, and sends the change once more', async () => {
    const { send, sent } = script(json({ csrf_token: 'old' }), json({ error: 'csrf' }, 403), json(guardianMe({ csrf_token: 'new' })), json({ lesson: { running: false } }));
    const api = new PortalApi(send);
    await api.signIn('guardian', 'alpha');
    await api.stopLesson('c1');
    expect(sent.map((s) => `${String(s.init.method)} ${s.address}`)).toEqual(['POST /api/session', 'DELETE /api/learners/c1/lesson', 'GET /api/me', 'DELETE /api/learners/c1/lesson']);
    expect(header(sent[1], 'X-CSRF-Token')).toBe('old');
    expect(header(sent[3], 'X-CSRF-Token')).toBe('new');
  });
  it('gives up after one more try: a token that is still refused is an error and not a loop', async () => {
    const { send, sent } = script(json({ error: 'csrf' }, 403), json(guardianMe()), json({ error: 'csrf' }, 403));
    await expect(new PortalApi(send).stopLesson('c1')).rejects.toMatchObject({ status: 403, code: 'csrf' });
    expect(sent).toHaveLength(3);
  });
  it('does not try again for a refusal of another kind', async () => {
    const { send, sent } = script(json({ error: 'forbidden_origin' }, 403));
    await expect(new PortalApi(send).stopLesson('c1')).rejects.toMatchObject({ code: 'forbidden_origin' });
    expect(sent).toHaveLength(1);
  });
  it('forgets the token on sign-out, whatever the server said', async () => {
    const { send, sent } = script(json({ csrf_token: 'tok' }), json({ error: 'server_error' }, 500), json({ lesson: { running: false } }));
    const api = new PortalApi(send);
    await api.signIn('guardian', 'alpha');
    await expect(api.signOut()).rejects.toMatchObject({ status: 500 });
    await api.stopLesson('c1');
    expect(header(sent[1], 'X-CSRF-Token')).toBe('tok');
    expect(header(sent[2], 'X-CSRF-Token')).toBeUndefined();
  });
});

describe('the browsers own fetch', () => {
  it('is the one place that reaches the network, and it passes the address and the options on as they are', async () => {
    const real = globalThis.fetch;
    const seen: unknown[] = [];
    globalThis.fetch = ((address: unknown, init: unknown) => {
      seen.push([address, init]);
      return Promise.resolve(json({}));
    }) as typeof fetch;
    try {
      await browserSend('/api/me', { method: 'GET' });
    } finally {
      globalThis.fetch = real;
    }
    expect(seen).toEqual([['/api/me', { method: 'GET' }]]);
  });
});

describe('an adults own account', () => {
  it('is the learner of the adult answer, and refused for a minor', async () => {
    const { send } = script(json({ role: 'adult', ...adultLearner() }), json({ role: 'minor', learner_id: 'm1', profile: { nickname: 'Mina', band: 'minor' } }));
    const api = new PortalApi(send);
    expect((await api.account({ kind: 'self' })).learner_id).toBe('a1');
    await expect(api.account({ kind: 'self' })).rejects.toMatchObject({ detail: 'not_allowed' });
  });
});
