import { describe, expect, it } from 'vitest';
import { ApiError } from '../../../src/console/api/client';
import { STALE_AFTER_MS } from '../../../src/console/logic/constants';
import type { Action } from '../../../src/console/logic/state';
import { runStream, type Fatal } from '../../../src/console/logic/stream';
import { FakeApi, FakeClock } from '../support/fakes';

const settle = async (): Promise<void> => {
  for (let i = 0; i < 10; i += 1) await Promise.resolve();
};

function rig(openError: ApiError | null = null) {
  const api = new FakeApi();
  api.openError = openError;
  const clock = new FakeClock();
  const actions: Action[] = [];
  const fatals: Fatal[] = [];
  const abort = new AbortController();
  const done = runStream(api, 'class-1', (a) => actions.push(a), clock, abort.signal, (w) => fatals.push(w));
  return { api, clock, actions, fatals, abort, done, types: () => actions.map((a) => a.type) };
}

describe('keeping the stream open', () => {
  it('opens it, hands over what it says, and notes the time each time', async () => {
    const r = rig();
    await settle();
    expect(r.types()).toEqual(['connecting', 'opened']);
    r.clock.time += 5;
    r.api.say({ a: 1 });
    r.api.keepalive();
    expect(r.actions.slice(2)).toEqual([
      { type: 'message', at: r.clock.time, message: { a: 1 } },
      { type: 'signal', at: r.clock.time },
    ]);
    r.abort.abort();
    await r.done;
  });
  it('says it is lost when it ends and opens it again after a second', async () => {
    const r = rig();
    await settle();
    r.api.endStream();
    await settle();
    expect(r.types()).toEqual(['connecting', 'opened', 'lost']);
    expect(r.api.opened).toBe(1);
    r.clock.advance(999);
    await settle();
    expect(r.api.opened).toBe(1);
    r.clock.advance(1);
    await settle();
    expect(r.api.opened).toBe(2);
    expect(r.types().slice(-2)).toEqual(['connecting', 'opened']);
    r.abort.abort();
    await r.done;
  });
  it('waits longer after each failure and starts again from a second once it has been open', async () => {
    const r = rig(new ApiError(0, 'network'));
    await settle();
    for (const wait of [1000, 2000, 4000]) {
      const before = r.types().filter((t) => t === 'lost').length;
      r.clock.advance(wait - 1);
      await settle();
      expect(r.types().filter((t) => t === 'lost').length).toBe(before);
      r.clock.advance(1);
      await settle();
    }
    expect(r.types().filter((t) => t === 'lost')).toHaveLength(4);
    r.api.openError = null;
    r.clock.advance(8000);
    await settle();
    expect(r.api.opened).toBe(1);
    r.api.endStream();
    await settle();
    r.clock.advance(1000); // the wait is a second again: the stream was good
    await settle();
    expect(r.api.opened).toBe(2);
    r.abort.abort();
    await r.done;
  });
  it('treats a stream that breaks like one that ends', async () => {
    const r = rig();
    await settle();
    r.api.breakStream();
    await settle();
    expect(r.types().at(-1)).toBe('lost');
    expect(r.fatals).toEqual([]);
    r.abort.abort();
    await r.done;
  });
  it('closes a connection that has gone quiet for longer than a keepalive can explain', async () => {
    const r = rig();
    await settle();
    r.clock.advance(STALE_AFTER_MS - 6000);
    await settle();
    expect(r.types()).not.toContain('lost');
    r.api.keepalive(); // a sign of life: the time starts again
    r.clock.advance(STALE_AFTER_MS - 6000);
    await settle();
    expect(r.types()).not.toContain('lost');
    r.clock.advance(11_000);
    await settle();
    expect(r.api.closed).toBe(1);
    expect(r.types()).toContain('lost');
    r.abort.abort();
    await r.done;
  });
  it('treats a message as a sign of life too', async () => {
    const r = rig();
    await settle();
    r.clock.advance(STALE_AFTER_MS - 6000);
    r.api.say({});
    r.clock.advance(STALE_AFTER_MS - 6000);
    await settle();
    expect(r.types()).not.toContain('lost');
    r.abort.abort();
    await r.done;
  });
  it('stops for good when the session is gone or the class is not the teacher’s', async () => {
    const gone = rig(new ApiError(401, 'unauthenticated'));
    await gone.done;
    expect(gone.fatals).toEqual(['signedOut']);
    expect(gone.types()).toEqual(['connecting']);
    const missing = rig(new ApiError(404, 'not_found'));
    await missing.done;
    expect(missing.fatals).toEqual(['notFound']);
  });
  it('stops when the page leaves, whatever it is doing, and does not open again', async () => {
    const r = rig();
    await settle();
    r.abort.abort();
    await r.done;
    expect(r.types()).toEqual(['connecting', 'opened']);
    r.clock.advance(60_000);
    expect(r.api.opened).toBe(1);
    expect(r.api.closed).toBe(1);
  });
  it('leaves no timer behind when a connection ends or the page leaves', async () => {
    const r = rig();
    await settle();
    expect(r.clock.liveTimers()).toBe(1);
    r.api.endStream();
    await settle();
    expect(r.clock.liveTimers()).toBe(0);
    r.clock.advance(1000);
    await settle();
    expect(r.clock.liveTimers()).toBe(1);
    r.abort.abort();
    await r.done;
    expect(r.clock.liveTimers()).toBe(0);
  });
  it('stops while it waits to open again', async () => {
    const r = rig();
    await settle();
    r.api.endStream();
    await settle();
    r.abort.abort();
    await r.done;
    expect(r.api.opened).toBe(1);
  });
});
