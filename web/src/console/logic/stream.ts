/**
 * Keeping the view stream open. The loop opens it, hands what it says to the reducer, and when it ends, breaks or goes quiet for longer
 * than a keepalive could explain, says so and opens it again after a wait that grows. A stream that the server refuses for good (the
 * session is gone, the class is not this teacher's) ends the loop and is told to the caller. Time is a port: a test moves it by hand.
 */

import { isNotFound, isSignedOut } from './errors';
import type { Action } from './state';
import type { ConsolePorts } from '../api/types';
import { backoffMs } from './backoff';
import { STALE_AFTER_MS, WATCH_EVERY_MS } from './constants';

export interface Clock {
  now(): number;
  every(ms: number, run: () => void): () => void;
  sleep(ms: number, abort: AbortSignal): Promise<void>;
}

export const browserClock: Clock = {
  now: () => Date.now(),
  every: (ms, run) => {
    const handle = setInterval(run, ms);
    return () => clearInterval(handle);
  },
  sleep: (ms, abort) =>
    new Promise((resolve) => {
      if (abort.aborted) return resolve();
      const done = (): void => {
        clearTimeout(handle);
        abort.removeEventListener('abort', done);
        resolve();
      };
      const handle = setTimeout(done, ms);
      abort.addEventListener('abort', done);
    }),
};

export type Fatal = 'signedOut' | 'notFound';

export async function runStream(
  api: ConsolePorts,
  classId: string,
  dispatch: (action: Action) => void,
  clock: Clock,
  abort: AbortSignal,
  onFatal: (why: Fatal) => void,
): Promise<void> {
  let attempt = 0;
  while (!abort.aborted) {
    dispatch({ type: 'connecting' });
    const connection = new AbortController();
    const stop = (): void => connection.abort();
    abort.addEventListener('abort', stop);
    let signalAt = clock.now();
    const watchdog = clock.every(WATCH_EVERY_MS, () => {
      if (clock.now() - signalAt > STALE_AFTER_MS) connection.abort(); // quiet for too long: the connection is dead, whatever it says
    });
    try {
      await api.watch(
        classId,
        {
          onOpen: () => {
            signalAt = clock.now();
            attempt = 0;
            dispatch({ type: 'opened', at: signalAt });
          },
          onSignal: () => {
            signalAt = clock.now();
            dispatch({ type: 'signal', at: signalAt });
          },
          onMessage: (message) => {
            signalAt = clock.now();
            dispatch({ type: 'message', at: signalAt, message });
          },
        },
        connection.signal,
      );
    } catch (error) {
      if (isSignedOut(error)) return onFatal('signedOut');
      if (isNotFound(error)) return onFatal('notFound');
    } finally {
      watchdog();
      abort.removeEventListener('abort', stop);
    }
    if (abort.aborted) return;
    dispatch({ type: 'lost', at: clock.now() });
    await clock.sleep(backoffMs(attempt), abort);
    attempt += 1;
  }
}
