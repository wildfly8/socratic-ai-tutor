import { ApiError } from '../../../src/console/api/client';
import type { CommandRequest, ConsolePorts, Me, StreamHandlers } from '../../../src/console/api/types';
import type { LocationPort } from '../../../src/console/location';
import type { Clock } from '../../../src/console/logic/stream';

/** A clock that a test moves by hand: `advance` runs what is due. */
export class FakeClock implements Clock {
  time = 1_000_000;
  private timers: { at: number; every: number; run: () => void; live: boolean }[] = [];
  private sleepers: { at: number; wake: () => void }[] = [];
  now = (): number => this.time;
  every = (ms: number, run: () => void): (() => void) => {
    const timer = { at: this.time + ms, every: ms, run, live: true };
    this.timers.push(timer);
    return () => {
      timer.live = false;
    };
  };
  sleep = (ms: number, abort: AbortSignal): Promise<void> =>
    new Promise((resolve) => {
      if (abort.aborted) return resolve();
      const sleeper = { at: this.time + ms, wake: resolve };
      this.sleepers.push(sleeper);
      abort.addEventListener('abort', () => resolve());
    });
  liveTimers = (): number => this.timers.filter((t) => t.live).length;
  advance(ms: number): void {
    const end = this.time + ms;
    for (;;) {
      const due = [...this.timers.filter((t) => t.live).map((t) => t.at), ...this.sleepers.map((s) => s.at)].filter((at) => at <= end);
      if (due.length === 0) break;
      this.time = Math.min(...due);
      for (const t of this.timers) if (t.live && t.at <= this.time) { t.at += t.every; t.run(); }
      const wake = this.sleepers.filter((s) => s.at <= this.time);
      this.sleepers = this.sleepers.filter((s) => s.at > this.time);
      for (const s of wake) s.wake();
    }
    this.time = end;
  }
}

/** A server that the screen talks to: its commands are written down and answered from a table; its stream is driven by the test. */
export class FakeApi implements ConsolePorts {
  account: Me = { operator_id: 'T-1', classes: ['class-1'] };
  signedIn = true;
  sent: { classId: string; request: CommandRequest; key: string }[] = [];
  fail = new Map<string, ApiError>(); // by command name
  opened = 0;
  closed = 0;
  openError: ApiError | null = null;
  private handlers: StreamHandlers | null = null;
  private end: (() => void) | null = null;
  private failStream: ((error: Error) => void) | null = null;

  me = async (): Promise<Me> => {
    if (!this.signedIn) throw new ApiError(401, 'unauthenticated');
    return this.account;
  };
  command = async (classId: string, request: CommandRequest, key: string): Promise<void> => {
    this.sent.push({ classId, request, key });
    const failure = this.fail.get(request.name);
    if (failure !== undefined) throw failure;
  };
  watch = (_classId: string, handlers: StreamHandlers, abort: AbortSignal): Promise<void> => {
    if (this.openError !== null) return Promise.reject(this.openError);
    this.opened += 1;
    this.handlers = handlers;
    handlers.onOpen();
    return new Promise<void>((resolve, reject) => {
      this.end = () => resolve();
      this.failStream = reject;
      abort.addEventListener('abort', () => {
        this.closed += 1;
        resolve();
      });
    });
  };
  say(message: unknown): void {
    this.handlers?.onMessage(message);
  }
  keepalive(): void {
    this.handlers?.onSignal();
  }
  endStream(): void {
    this.end?.();
  }
  breakStream(): void {
    this.failStream?.(new ApiError(0, 'network'));
  }
  names(): string[] {
    return this.sent.map((s) => s.request.name);
  }
}

export function memoryLocation(initial = ''): LocationPort & { hash: string } {
  const listeners = new Set<() => void>();
  const loc = {
    hash: initial,
    getHash: () => loc.hash,
    setHash: (h: string) => {
      loc.hash = h;
      for (const l of listeners) l();
    },
    subscribe: (l: () => void) => {
      listeners.add(l);
      return () => listeners.delete(l);
    },
  };
  return loc;
}

export const fakePage = () => ({ documentElement: { lang: '' }, title: '', getElementById: () => ({ focus: () => undefined }) });
