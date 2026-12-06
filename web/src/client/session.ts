/**
 * The client's connection to the voice gateway (specs/006-voice/contracts/voice-protocol.md), with the client's rules:
 *
 * - `hello` is the first frame of every connection, with a new UUIDv7 connection id every time, a reconnection's included
 *   (`001` derives the resume command's id from it, TUT-D3); the session token is held privately and appears in `hello`
 *   and nowhere else;
 * - the connection is open at the gateway's first `state` message, which is when the audio may flow;
 * - a connection that is lost, or closed with reason `error`, is retried with a backoff (`backoff.ts`) for a bounded number
 *   of attempts, counted since the last successful open, then the session gives up (`gave_up`) until it is asked to start
 *   again;
 * - a connection closed with reason `fenced` (another tablet took the lesson over, the tablet's epoch is no longer the
 *   session's) or `ended` closes for good: no reconnection, however long it waits, for a fenced tablet would fence the
 *   other one in turn;
 * - the learner's audio goes out only in frames the gateway accepts (a whole number of 10 ms, at most a second: anything
 *   else makes the gateway close the connection) and is dropped, not queued, when the network cannot keep up;
 * - a typed message goes out only as the gateway accepts it (some text, at most 2000 characters, `encodeText`), and only on
 *   an open connection: it is never queued for a later one, so that a message the learner typed cannot arrive after the
 *   lesson has moved on; the caller is told when it did not go and keeps the draft;
 * - frames it does not understand are ignored and counted, never quoted.
 *
 * The socket, the timers, the randomness and the connection ids come in through `SessionEnv`, so every rule is tested
 * without a network.
 */

import { DEFAULT_BACKOFF, backoffDelayMs, validateBackoff, type BackoffConfig } from './backoff';
import { encodeHello, encodeStop, encodeTalkButton, encodeText, type TextError } from '../protocol/encode';
import { decodeFrame } from '../protocol/decode';
import { isValidAudioFrameSize } from '../protocol/audio';
import type { CaptionMessage, GatewayState } from '../protocol/messages';

/** The part of a WebSocket that the session uses; a `WebSocket` is one. */
export interface SocketLike {
  binaryType: BinaryType;
  readonly readyState: number;
  readonly bufferedAmount: number;
  send(data: string | ArrayBufferView<ArrayBuffer>): void;
  close(code?: number, reason?: string): void;
  // eslint-disable-next-line @typescript-eslint/no-explicit-any -- a WebSocket's own event types are narrower than any structural type
  onopen: ((event: any) => void) | null;
  // eslint-disable-next-line @typescript-eslint/no-explicit-any
  onmessage: ((event: any) => void) | null;
  // eslint-disable-next-line @typescript-eslint/no-explicit-any
  onclose: ((event: any) => void) | null;
  // eslint-disable-next-line @typescript-eslint/no-explicit-any
  onerror: ((event: any) => void) | null;
}

export interface SessionEnv {
  openSocket(url: string): SocketLike;
  /** Runs `fn` after `ms` milliseconds; the returned function cancels it. */
  setTimer(fn: () => void, ms: number): () => void;
  random(): number;
  newConnectionId(): string;
}

export type SessionStatus =
  | { readonly name: 'idle' }
  | { readonly name: 'connecting' }
  | { readonly name: 'open' }
  | { readonly name: 'waiting'; readonly attempt: number; readonly delayMs: number }
  | { readonly name: 'gave_up' }
  | { readonly name: 'fenced' }
  | { readonly name: 'ended' }
  | { readonly name: 'stopped' };

export type SessionEvent =
  | { readonly kind: 'status'; readonly status: SessionStatus }
  | { readonly kind: 'state'; readonly state: GatewayState }
  | { readonly kind: 'caption'; readonly caption: CaptionMessage }
  | { readonly kind: 'audio'; readonly bytes: Uint8Array };

/** What became of a typed message: it went, or why it did not. */
export type SendResult = { readonly ok: true } | { readonly ok: false; readonly reason: 'not_open' | 'failed' | TextError };

export interface SessionOptions {
  readonly url: string;
  readonly token: string;
  readonly env: SessionEnv;
  readonly onEvent: (event: SessionEvent) => void;
  readonly backoff?: BackoffConfig;
  /** Audio is dropped, not queued, while more than this many bytes wait in the socket (about two seconds). */
  readonly maxBufferedBytes?: number;
}

const OPEN = 1; // WebSocket.OPEN
const PROBE_ID = 'probe';
const NORMAL_CLOSURE = 1000;

export class GatewaySession {
  readonly #url: string;
  readonly #token: string;
  readonly #env: SessionEnv;
  readonly #onEvent: (event: SessionEvent) => void;
  readonly #backoff: BackoffConfig;
  readonly #maxBuffered: number;
  #status: SessionStatus = { name: 'idle' };
  #socket: SocketLike | null = null;
  #generation = 0;
  #attempt = 0;
  #cancelRetry: (() => void) | null = null;
  // counts only, never content (constitution VIII)
  readonly #stats = { framesIgnored: 0, audioRejected: 0, audioDropped: 0, connections: 0, callbackErrors: 0 };

  constructor(options: SessionOptions) {
    this.#url = options.url;
    this.#token = options.token;
    this.#env = options.env;
    this.#onEvent = options.onEvent;
    this.#backoff = validateBackoff(options.backoff ?? DEFAULT_BACKOFF);
    this.#maxBuffered = options.maxBufferedBytes ?? 64_000;
  }

  get status(): SessionStatus {
    return this.#status;
  }

  stats(): { framesIgnored: number; audioRejected: number; audioDropped: number; connections: number; callbackErrors: number } {
    return { ...this.#stats };
  }

  /** The credential stays out of every serialization of the session. */
  toJSON(): { status: string } {
    return { status: this.#status.name };
  }
  toString(): string {
    return `GatewaySession(${this.#status.name})`;
  }

  start(): void {
    const name = this.#status.name;
    if (name !== 'idle' && name !== 'stopped' && name !== 'gave_up') return; // fenced and ended stay closed
    if (!encodeHello(this.#token, PROBE_ID).ok) {
      this.#setStatus({ name: 'gave_up' }); // a token the gateway would refuse cannot be mended by trying again
      return;
    }
    this.#attempt = 0;
    this.#connect();
  }

  stop(): void {
    const name = this.#status.name;
    this.#cancelPendingRetry();
    this.#closeSocket();
    if (name === 'idle' || name === 'stopped' || name === 'gave_up' || name === 'fenced' || name === 'ended') return;
    this.#setStatus({ name: 'stopped' });
  }

  /** Sends one frame of the learner's audio; false when it did not go (not open, a size the gateway refuses, a congested socket). */
  sendAudio(frame: Uint8Array<ArrayBuffer>): boolean {
    const socket = this.#socket;
    if (this.#status.name !== 'open' || socket === null || socket.readyState !== OPEN) return false;
    if (!isValidAudioFrameSize(frame.byteLength)) {
      this.#stats.audioRejected += 1;
      return false;
    }
    if (socket.bufferedAmount > this.#maxBuffered) {
      this.#stats.audioDropped += 1;
      return false;
    }
    try {
      socket.send(frame);
      return true;
    } catch {
      return false;
    }
  }

  sendTalkButton(down: boolean): boolean {
    return this.#sendText(encodeTalkButton(down));
  }

  /** Sends one typed message. It goes only on an open connection and only as the gateway accepts it; otherwise nothing is sent and the result says why. */
  sendText(text: string, pasted: boolean): SendResult {
    const encoded = encodeText(text, pasted);
    if (!encoded.ok) return { ok: false, reason: encoded.error };
    if (!this.#isOpen()) return { ok: false, reason: 'not_open' };
    return this.#sendText(encoded.text) ? { ok: true } : { ok: false, reason: 'failed' };
  }

  /** Sends the Stop control: the learner ends the lesson from the screen. */
  sendStop(): boolean {
    return this.#sendText(encodeStop());
  }

  #isOpen(): boolean {
    const socket = this.#socket;
    return this.#status.name === 'open' && socket !== null && socket.readyState === OPEN;
  }

  #sendText(text: string): boolean {
    const socket = this.#socket;
    if (!this.#isOpen() || socket === null) return false;
    try {
      socket.send(text);
      return true;
    } catch {
      return false;
    }
  }

  // --- connecting ------------------------------------------------------------------------------------------------

  #connect(): void {
    this.#cancelRetry = null;
    const connectionId = this.#env.newConnectionId();
    const generation = ++this.#generation;
    this.#setStatus({ name: 'connecting' });
    if (this.#status.name !== 'connecting') return; // stopped from inside the callback
    let socket: SocketLike;
    try {
      socket = this.#env.openSocket(this.#url);
    } catch {
      this.#fail();
      return;
    }
    this.#socket = socket;
    this.#stats.connections += 1;
    socket.binaryType = 'arraybuffer';
    socket.onopen = () => {
      if (generation === this.#generation) this.#hello(socket, connectionId);
    };
    socket.onmessage = (event: { data: unknown }) => {
      if (generation === this.#generation) this.#frame(event.data);
    };
    socket.onclose = () => {
      if (generation !== this.#generation) return;
      this.#socket = null;
      if (this.#status.name === 'connecting' || this.#status.name === 'open') this.#fail();
    };
    socket.onerror = () => undefined; // a close event follows
  }

  #hello(socket: SocketLike, connectionId: string): void {
    const hello = encodeHello(this.#token, connectionId);
    if (!hello.ok) {
      this.#closeSocket();
      this.#setStatus({ name: 'gave_up' });
      return;
    }
    try {
      socket.send(hello.text);
    } catch {
      this.#closeSocket();
      this.#fail();
    }
  }

  // --- what the gateway says -----------------------------------------------------------------------------------------

  #frame(data: unknown): void {
    const frame = decodeFrame(data);
    if (frame.kind === 'invalid') {
      this.#stats.framesIgnored += 1;
      return;
    }
    if (frame.kind === 'audio') {
      if (this.#status.name === 'open') this.#emit({ kind: 'audio', bytes: frame.bytes });
      else this.#stats.framesIgnored += 1;
      return;
    }
    const message = frame.message;
    if (message.type === 'closed') {
      this.#closedBy(message.reason);
      return;
    }
    if (message.type === 'state') {
      if (this.#status.name === 'connecting') {
        this.#attempt = 0; // a connection that got this far was a success: the next loss starts from the first delay
        this.#setStatus({ name: 'open' });
      }
      if (this.#status.name === 'open') this.#emit({ kind: 'state', state: message.state });
      return;
    }
    if (this.#status.name === 'open') this.#emit({ kind: 'caption', caption: message });
  }

  #closedBy(reason: 'fenced' | 'ended' | 'error'): void {
    if (this.#status.name !== 'connecting' && this.#status.name !== 'open') return;
    this.#closeSocket();
    if (reason === 'fenced') this.#setStatus({ name: 'fenced' });
    else if (reason === 'ended') this.#setStatus({ name: 'ended' });
    else this.#fail();
  }

  // --- failing and retrying ----------------------------------------------------------------------------------------

  #fail(): void {
    this.#attempt += 1;
    if (this.#attempt > this.#backoff.maxAttempts) {
      this.#setStatus({ name: 'gave_up' });
      return;
    }
    const delayMs = backoffDelayMs(this.#attempt, this.#backoff, () => this.#env.random());
    this.#setStatus({ name: 'waiting', attempt: this.#attempt, delayMs });
    if (this.#status.name !== 'waiting') return; // stopped from inside the callback
    this.#cancelRetry = this.#env.setTimer(() => {
      this.#cancelRetry = null;
      if (this.#status.name === 'waiting') this.#connect();
    }, delayMs);
  }

  #cancelPendingRetry(): void {
    this.#cancelRetry?.();
    this.#cancelRetry = null;
  }

  /** Lets go of the socket: its later events are of an old generation and are ignored. */
  #closeSocket(): void {
    const socket = this.#socket;
    this.#socket = null;
    this.#generation += 1;
    if (socket === null) return;
    try {
      socket.close(NORMAL_CLOSURE);
    } catch {
      /* already gone */
    }
  }

  #setStatus(status: SessionStatus): void {
    this.#status = status;
    this.#emit({ kind: 'status', status });
  }

  #emit(event: SessionEvent): void {
    try {
      this.#onEvent(event);
    } catch {
      this.#stats.callbackErrors += 1; // a broken screen must not break the connection
    }
  }
}
