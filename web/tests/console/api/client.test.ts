import { describe, expect, it } from 'vitest';
import { ApiError, ConsoleApi, errorOf, routeOf, type Send } from '../../../src/console/api/client';
import { CSRF_COOKIE, browserCsrf, readCookie } from '../../../src/console/api/csrf';
import type { StreamHandlers } from '../../../src/console/api/types';
import { view, wire } from '../support/data';

interface Sent {
  address: string;
  init: RequestInit;
}
function script(...answers: (Response | Error)[]): { send: Send; sent: Sent[] } {
  const sent: Sent[] = [];
  const queue = [...answers];
  const send: Send = (address, init) => {
    sent.push({ address, init });
    const next = queue.shift() ?? new Response(null, { status: 204 });
    return next instanceof Error ? Promise.reject(next) : Promise.resolve(next);
  };
  return { send, sent };
}
const json = (body: unknown, status = 200): Response => new Response(JSON.stringify(body), { status, headers: { 'content-type': 'application/json' } });
const header = (s: Sent | undefined, name: string): string | undefined => (s?.init.headers as Record<string, string> | undefined)?.[name];
const token = (value: string | null = 'tok') => ({ read: () => value });

describe('the routes of the commands', () => {
  it('are the routes of the contract', () => {
    const at = (request: Parameters<typeof routeOf>[0]) => routeOf(request).path;
    expect(at({ name: 'start' })).toBe('/api/classes/{class}/start');
    expect(at({ name: 'pause' })).toBe('/api/classes/{class}/pause');
    expect(at({ name: 'resume' })).toBe('/api/classes/{class}/resume');
    expect(at({ name: 'skip' })).toBe('/api/classes/{class}/skip');
    expect(at({ name: 'cue' })).toBe('/api/classes/{class}/cue');
    expect(at({ name: 'end' })).toBe('/api/classes/{class}/end');
    expect(at({ name: 'openBreakout', body: { members: ['c1'] } })).toBe('/api/classes/{class}/breakouts');
    expect(at({ name: 'takeover', room: 'b1' })).toBe('/api/classes/{class}/rooms/b1/takeover');
    expect(at({ name: 'release', room: 'b1' })).toBe('/api/classes/{class}/rooms/b1/release');
    expect(at({ name: 'invite', room: 'main', child: 'c1' })).toBe('/api/classes/{class}/rooms/main/invite');
    expect(at({ name: 'ack', room: 'b1' })).toBe('/api/classes/{class}/rooms/b1/ack');
    expect(at({ name: 'ackAlert', room: 'b1', body: { alert_id: 'a1' } })).toBe('/api/classes/{class}/rooms/b1/ack');
    expect(at({ name: 'remove', child: 'c9' })).toBe('/api/classes/{class}/children/c9/remove');
  });
  it('carry a body only where the contract has one', () => {
    expect(routeOf({ name: 'pause' }).body).toBeNull();
    expect(routeOf({ name: 'takeover', room: 'main' }).body).toBeNull();
    expect(routeOf({ name: 'invite', room: 'main', child: 'c1' }).body).toEqual({ participant_id: 'c1' });
    expect(routeOf({ name: 'cue', body: { kind: 'reanchor' } }).body).toEqual({ kind: 'reanchor' });
    expect(routeOf({ name: 'openBreakout', body: { members: ['c1', 'c2'] } }).body).toEqual({ members: ['c1', 'c2'] });
  });
  it('encode what they put in an address', () => {
    expect(routeOf({ name: 'takeover', room: 'a/b' }).path).toContain('rooms/a%2Fb/');
    expect(routeOf({ name: 'remove', child: '../x' }).path).toContain('children/..%2Fx/');
  });
});

describe('what the console sends', () => {
  it('asks its own server by a relative address, with its own cookies and no cache', async () => {
    const { send, sent } = script(json({ operator_id: 'T-1', classes: [] }));
    await new ConsoleApi(send, token()).me();
    expect(sent[0]?.address).toBe('/api/me');
    expect(sent[0]?.init).toMatchObject({ method: 'GET', credentials: 'same-origin', cache: 'no-store', redirect: 'error', referrerPolicy: 'no-referrer', body: null });
  });
  it('sends a command as a POST with the token twice over (cookie and header) and its key', async () => {
    const { send, sent } = script();
    await new ConsoleApi(send, token('tok-1')).command('class-1', { name: 'pause' }, 'c-1');
    expect(sent[0]?.address).toBe('/api/classes/class-1/pause');
    expect(sent[0]?.init.method).toBe('POST');
    expect(header(sent[0], 'X-CSRF-Token')).toBe('tok-1');
    expect(header(sent[0], 'Idempotency-Key')).toBe('c-1');
    expect(header(sent[0], 'Content-Type')).toBeUndefined();
    expect(sent[0]?.init.body).toBeNull();
  });
  it('sends JSON when there is a body', async () => {
    const { send, sent } = script();
    await new ConsoleApi(send, token()).command('class-1', { name: 'openBreakout', body: { members: ['c1'] } }, 'k');
    expect(header(sent[0], 'Content-Type')).toBe('application/json');
    expect(JSON.parse(String(sent[0]?.init.body))).toEqual({ members: ['c1'] });
  });
  it('sends no token when it has none, and the server refuses', async () => {
    const { send, sent } = script(json({ error: 'csrf' }, 403), json({ operator_id: 'T-1', classes: [] }), new Response(null, { status: 204 }));
    await new ConsoleApi(send, token(null)).command('class-1', { name: 'pause' }, 'k');
    expect(header(sent[0], 'X-CSRF-Token')).toBeUndefined();
    expect(sent.map((s) => s.address)).toEqual(['/api/classes/class-1/pause', '/api/me', '/api/classes/class-1/pause']);
  });
  it('asks for a fresh token once when the server says it does not fit, and sends the command again with the same key', async () => {
    const { send, sent } = script(json({ error: 'csrf' }, 403), json({ operator_id: 'T-1', classes: [] }), json({ error: 'csrf' }, 403), json({ operator_id: 'T-1', classes: [] }));
    await expect(new ConsoleApi(send, token()).command('class-1', { name: 'pause' }, 'same')).rejects.toMatchObject({ status: 403, code: 'csrf' });
    expect(sent).toHaveLength(3); // once, the renewal, once more: then it gives up
    expect(header(sent[0], 'Idempotency-Key')).toBe('same');
    expect(header(sent[2], 'Idempotency-Key')).toBe('same');
  });
  it('renews the token only when the refusal is about the token', async () => {
    const { send, sent } = script(json({ error: 'forbidden_origin' }, 403));
    await expect(new ConsoleApi(send, token()).command('class-1', { name: 'pause' }, 'k')).rejects.toMatchObject({ status: 403, code: 'forbidden_origin' });
    expect(sent).toHaveLength(1);
  });
  it('turns a refusal into a typed error with the server’s code and nothing else', async () => {
    const { send } = script(json({ error: 'not-invitable', child: 'Qxc' }, 409));
    const error = await new ConsoleApi(send, token()).command('class-1', { name: 'invite', room: 'main', child: 'c1' }, 'k').catch((e: unknown) => e);
    expect(error).toBeInstanceOf(ApiError);
    expect(error).toMatchObject({ status: 409, code: 'not-invitable', message: 'not-invitable' });
  });
  it('says network for a request that did not get an answer, and internal for a 500 with no code', async () => {
    const { send } = script(new TypeError('x'), new Response('<html>', { status: 500 }));
    const api = new ConsoleApi(send, token());
    await expect(api.command('c', { name: 'pause' }, 'k')).rejects.toMatchObject({ status: 0, code: 'network' });
    await expect(api.command('c', { name: 'pause' }, 'k')).rejects.toMatchObject({ status: 500, code: 'internal' });
  });
  it('tells the page when the session is gone', async () => {
    let told = 0;
    const { send } = script(json({ error: 'unauthenticated' }, 401), json({ error: 'unauthenticated' }, 401));
    const api = new ConsoleApi(send, token(), () => (told += 1));
    await expect(api.me()).rejects.toMatchObject({ status: 401 });
    await expect(api.command('c', { name: 'pause' }, 'k')).rejects.toMatchObject({ status: 401 });
    expect(told).toBe(2);
  });
  it('ignores a code that is not a short word', () => {
    expect(errorOf(400, { error: 'x'.repeat(101) }).code).toBe('unknown');
    expect(errorOf(404, null).code).toBe('unknown');
    expect(errorOf(502, []).code).toBe('internal');
    expect(errorOf(409, { error: 'stale' }).code).toBe('stale');
  });
});

describe('the stream', () => {
  const handlers = () => {
    const log: string[] = [];
    const h: StreamHandlers = { onOpen: () => log.push('open'), onSignal: () => log.push('signal'), onMessage: (m) => log.push(`message ${JSON.stringify(m)}`) };
    return { log, h };
  };
  const streamOf = (...chunks: string[]): Response =>
    new Response(new ReadableStream({ start(c) { for (const x of chunks) c.enqueue(new TextEncoder().encode(x)); c.close(); } }), { status: 200 });

  it('opens the view of the class, asks for an event stream, and hands over what it hears', async () => {
    const { send, sent } = script(streamOf(': keepalive\n\n', `data: ${JSON.stringify(wire(view()))}\n\n`, 'data: not json\n\n'));
    const { log, h } = handlers();
    await new ConsoleApi(send, token()).watch('class-1', h, new AbortController().signal);
    expect(sent[0]?.address).toBe('/api/classes/class-1/view');
    expect(header(sent[0], 'Accept')).toBe('text/event-stream');
    expect(log[0]).toBe('open');
    expect(log[1]).toBe('signal');
    expect(log[2]).toContain('"status":"Running"');
    expect(log[3]).toBe('message undefined'); // what is not JSON is handed over as nothing: the decoder refuses it
  });
  it('reads a multi-byte character that is split between two pieces', async () => {
    const bytes = new TextEncoder().encode('data: "한"\n\n');
    const response = new Response(new ReadableStream({ start(c) { c.enqueue(bytes.slice(0, 8)); c.enqueue(bytes.slice(8)); c.close(); } }));
    const { log, h } = handlers();
    await new ConsoleApi(script(response).send, token()).watch('c', h, new AbortController().signal);
    expect(log).toContain('message "한"');
  });
  it('rejects with the server’s error when it cannot be opened, and says when the session is gone', async () => {
    let told = 0;
    const { send } = script(json({ error: 'not_found' }, 404), json({ error: 'unauthenticated' }, 401));
    const api = new ConsoleApi(send, token(), () => (told += 1));
    await expect(api.watch('c', handlers().h, new AbortController().signal)).rejects.toMatchObject({ status: 404, code: 'not_found' });
    await expect(api.watch('c', handlers().h, new AbortController().signal)).rejects.toMatchObject({ status: 401 });
    expect(told).toBe(1);
  });
  it('ends quietly when the page aborts it, and fails as a network error when the stream breaks by itself', async () => {
    const breaking = (signal: AbortSignal | null | undefined): Response =>
      new Response(new ReadableStream({ start(c) { signal?.addEventListener('abort', () => c.error(new TypeError('aborted'))); if (signal === undefined) c.error(new TypeError('cut')); } }));
    const abort = new AbortController();
    const send: Send = (_a, init) => Promise.resolve(breaking(init.signal));
    const done = new ConsoleApi(send, token()).watch('c', handlers().h, abort.signal);
    abort.abort();
    await expect(done).resolves.toBeUndefined();
    const cut: Send = () => Promise.resolve(breaking(undefined));
    await expect(new ConsoleApi(cut, token()).watch('c', handlers().h, new AbortController().signal)).rejects.toMatchObject({ status: 0, code: 'network' });
  });
});

describe('the token', () => {
  it('is read from the one cookie the server issues', () => {
    expect(readCookie(`a=1; ${CSRF_COOKIE}=abc; b=2`, CSRF_COOKIE)).toBe('abc');
    expect(readCookie('a=1', CSRF_COOKIE)).toBeNull();
    expect(readCookie(`${CSRF_COOKIE}=`, CSRF_COOKIE)).toBeNull();
    expect(readCookie(`x${CSRF_COOKIE}=abc`, CSRF_COOKIE)).toBeNull();
    expect(readCookie(`${CSRF_COOKIE}=a=b`, CSRF_COOKIE)).toBe('a=b');
    expect(browserCsrf({ cookie: `${CSRF_COOKIE}=zz` }).read()).toBe('zz');
  });
});
