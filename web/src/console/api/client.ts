/**
 * The console's one connection to the network: the API of its own server, by relative addresses, with the browser's own cookies.
 *
 * The session is an HttpOnly `__Host-` cookie that script cannot read. A change carries the CSRF token (`X-CSRF-Token`, read from the cookie
 * the server issued with `GET /api/me`) and an `Idempotency-Key`, which is the command's cause (FAC-D15): the same key is sent again when a
 * command is retried, so that a command is applied once however often it is sent. When the server says the token does not fit (a session
 * renewed in another tab) the client asks `GET /api/me` for a fresh one and sends the command once more with the same key. Nothing is
 * stored and nothing is logged: a view holds children's nicknames.
 */

import { decodeMe, DecodeError } from './decode';
import type { CsrfSource } from './csrf';
import { SseParser } from './sse';
import type { CommandRequest, ConsolePorts, Me, StreamHandlers } from './types';

export class ApiError extends Error {
  readonly status: number; // 0: the server could not be reached
  readonly code: string; // `network` when it could not be; else the server's `error`
  constructor(status: number, code: string) {
    super(code);
    this.name = 'ApiError';
    this.status = status;
    this.code = code;
  }
}

export type Send = (address: string, init: RequestInit) => Promise<Response>;

/** The browser's own `fetch`: the only place in the console that reaches the network. */
export const browserSend: Send = (address, init) => fetch(address, init);

const SHORT = 100;
const shortText = (value: unknown): string | null => (typeof value === 'string' && value.length > 0 && value.length <= SHORT ? value : null);

async function readJson(response: Response): Promise<unknown> {
  try {
    return await response.json();
  } catch {
    return null;
  }
}

export function errorOf(status: number, body: unknown): ApiError {
  const fields = typeof body === 'object' && body !== null && !Array.isArray(body) ? (body as Record<string, unknown>) : {};
  return new ApiError(status, shortText(fields['error']) ?? (status >= 500 ? 'internal' : 'unknown'));
}

const enc = encodeURIComponent;

/** The address and the body of a command: the routes of `contracts/teacher-console-api.md`, and nothing else. */
export function routeOf(request: CommandRequest): { path: string; body: Record<string, unknown> | null } {
  const cls = '/api/classes/{class}';
  const room = (rest: string): string => `${cls}/rooms/${enc(request.room ?? '')}/${rest}`;
  switch (request.name) {
    case 'start':
    case 'pause':
    case 'resume':
    case 'skip':
    case 'cue':
    case 'end':
      return { path: `${cls}/${request.name}`, body: request.body === undefined ? null : { ...request.body } };
    case 'openBreakout':
      return { path: `${cls}/breakouts`, body: { ...request.body } };
    case 'takeover':
    case 'release':
      return { path: room(request.name), body: null };
    case 'invite': // the route names the room only (009's table): the child is in the body, as `participant_id`, the name the remove route gives it
      return { path: room('invite'), body: { participant_id: request.child ?? '' } };
    case 'ack':
    case 'ackAlert':
      return { path: room('ack'), body: request.body === undefined ? null : { ...request.body } };
    case 'remove':
      return { path: `${cls}/children/${enc(request.child ?? '')}/remove`, body: null };
  }
}

export class ConsoleApi implements ConsolePorts {
  private readonly send: Send;
  private readonly csrf: CsrfSource;
  private readonly onUnauthenticated: () => void;

  constructor(send: Send, csrf: CsrfSource, onUnauthenticated: () => void = () => undefined) {
    this.send = send;
    this.csrf = csrf;
    this.onUnauthenticated = onUnauthenticated;
  }

  private async fetchOnce(method: string, path: string, headers: Record<string, string>, body: unknown, signal?: AbortSignal): Promise<Response> {
    try {
      return await this.send(path, {
        method,
        headers,
        body: body === null || body === undefined ? null : JSON.stringify(body),
        credentials: 'same-origin',
        cache: 'no-store',
        redirect: 'error',
        referrerPolicy: 'no-referrer',
        ...(signal === undefined ? {} : { signal }),
      });
    } catch {
      throw new ApiError(0, 'network');
    }
  }

  async me(): Promise<Me> {
    const response = await this.fetchOnce('GET', '/api/me', { Accept: 'application/json' }, null);
    const answer = await readJson(response);
    if (!response.ok) {
      const error = errorOf(response.status, answer);
      if (error.status === 401) this.onUnauthenticated();
      throw error;
    }
    return decodeMe(answer);
  }

  async command(classId: string, request: CommandRequest, key: string, again = true): Promise<void> {
    const { path, body } = routeOf(request);
    const headers: Record<string, string> = { Accept: 'application/json', 'Idempotency-Key': key };
    if (body !== null) headers['Content-Type'] = 'application/json';
    const token = this.csrf.read();
    if (token !== null) headers['X-CSRF-Token'] = token;
    const response = await this.fetchOnce('POST', path.replace('{class}', enc(classId)), headers, body);
    if (response.ok) return;
    const error = errorOf(response.status, await readJson(response));
    if (error.status === 401) this.onUnauthenticated();
    if (error.status === 403 && error.code === 'csrf' && again) {
      await this.me(); // the token that fits this session
      return this.command(classId, request, key, false); // the same key: a command is applied once
    }
    throw error;
  }

  async watch(classId: string, handlers: StreamHandlers, abort: AbortSignal): Promise<void> {
    const response = await this.fetchOnce('GET', `/api/classes/${enc(classId)}/view`, { Accept: 'text/event-stream' }, null, abort);
    if (!response.ok) {
      const error = errorOf(response.status, await readJson(response));
      if (error.status === 401) this.onUnauthenticated();
      throw error;
    }
    if (response.body === null) throw new ApiError(0, 'network');
    handlers.onOpen();
    const reader = response.body.getReader();
    const decoder = new TextDecoder();
    const parser = new SseParser();
    try {
      for (;;) {
        const { done, value } = await reader.read();
        if (done) return;
        for (const item of parser.push(decoder.decode(value, { stream: true }))) {
          if (item.kind === 'comment') handlers.onSignal();
          else handlers.onMessage(parseJson(item.data));
        }
      }
    } catch (error) {
      if (abort.aborted) return;
      throw error instanceof ApiError || error instanceof DecodeError ? error : new ApiError(0, 'network');
    } finally {
      reader.cancel().catch(() => undefined);
    }
  }
}

function parseJson(text: string): unknown {
  try {
    return JSON.parse(text);
  } catch {
    return undefined; // not JSON: the decoder refuses it
  }
}
