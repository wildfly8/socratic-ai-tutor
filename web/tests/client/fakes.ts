import type { SessionEnv, SocketLike } from '../../src/client/session';

/** A WebSocket that the test drives by hand. `close()` fires nothing by itself, as a real socket's close event comes later. */
export class FakeSocket implements SocketLike {
  binaryType: BinaryType = 'blob';
  readyState = 0;
  bufferedAmount = 0;
  sent: Array<string | Uint8Array> = [];
  closedWith: number | null = null;
  onopen: ((event: unknown) => void) | null = null;
  onmessage: ((event: { data: unknown }) => void) | null = null;
  onclose: ((event: unknown) => void) | null = null;
  onerror: ((event: unknown) => void) | null = null;

  constructor(readonly url: string) {}

  send(data: string | ArrayBuffer | ArrayBufferView<ArrayBufferLike>): void {
    if (this.readyState !== 1) throw new Error('the socket is not open');
    this.sent.push(typeof data === 'string' ? data : ArrayBuffer.isView(data) ? new Uint8Array(data.buffer, data.byteOffset, data.byteLength).slice() : new Uint8Array(data).slice());
  }
  close(code?: number): void {
    this.closedWith = code ?? 1005;
    this.readyState = 3;
  }

  // what the network and the server do
  open(): void {
    this.readyState = 1;
    this.onopen?.({});
  }
  // A socket delivers nothing before it is open or after it is closed; `ghost*` delivers a late event all the same, as a
  // browser can after the page has let go of a socket, to prove that the session ignores it.
  say(message: Record<string, unknown>): void {
    this.sayText(JSON.stringify(message));
  }
  sayText(text: string): void {
    if (this.readyState === 1) this.onmessage?.({ data: text });
  }
  sayAudio(bytes: Uint8Array): void {
    if (this.readyState === 1) this.onmessage?.({ data: bytes.slice().buffer });
  }
  ghostSay(message: Record<string, unknown>): void {
    this.onmessage?.({ data: JSON.stringify(message) });
  }
  drop(): void {
    this.readyState = 3;
    this.onclose?.({});
  }

  get texts(): Array<Record<string, unknown>> {
    return this.sent.filter((frame): frame is string => typeof frame === 'string').map((text) => JSON.parse(text) as Record<string, unknown>);
  }
  get binaries(): Uint8Array[] {
    return this.sent.filter((frame): frame is Uint8Array => typeof frame !== 'string');
  }
  get live(): boolean {
    return this.closedWith === null && this.readyState !== 3;
  }
}

/** The clock, the timers, the randomness and the sockets of a session, all under the test's hand. */
export class FakeEnv implements SessionEnv {
  sockets: FakeSocket[] = [];
  time = 0;
  idCounter = 0;
  randoms: number[] = [];
  failOpen = 0; // the next sockets throw when constructed
  private timers: Array<{ at: number; fn: () => void; cancelled: boolean }> = [];

  openSocket(url: string): FakeSocket {
    if (this.failOpen > 0) {
      this.failOpen -= 1;
      throw new Error('SecurityError');
    }
    const socket = new FakeSocket(url);
    this.sockets.push(socket);
    return socket;
  }
  setTimer(fn: () => void, ms: number): () => void {
    const timer = { at: this.time + ms, fn, cancelled: false };
    this.timers.push(timer);
    return () => {
      timer.cancelled = true;
    };
  }
  random = (): number => this.randoms.shift() ?? 0.5;
  now = (): number => this.time;
  newConnectionId = (): string => `conn-${++this.idCounter}`;

  get pendingTimers(): number {
    return this.timers.filter((timer) => !timer.cancelled).length;
  }
  get last(): FakeSocket {
    const socket = this.sockets[this.sockets.length - 1];
    if (socket === undefined) throw new Error('no socket was opened');
    return socket;
  }
  /** Moves the clock and runs the timers that fall due, in order. */
  advance(ms: number): void {
    const until = this.time + ms;
    for (;;) {
      const due = this.timers.filter((timer) => !timer.cancelled && timer.at <= until).sort((a, b) => a.at - b.at)[0];
      if (due === undefined) break;
      this.time = Math.max(this.time, due.at);
      due.cancelled = true;
      due.fn();
    }
    this.time = until;
  }
}
