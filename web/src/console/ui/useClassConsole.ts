import { useCallback, useEffect, useReducer, useRef, useState } from 'react';
import type { CommandRequest, ConsolePorts } from '../api/types';
import { ACK_EVERY_S, TICK_MS } from '../logic/constants';
import { heartbeatTargets, targetOf, type NewKey } from '../logic/commands';
import { isSignedOut } from '../logic/errors';
import { initialState, reduce, viewOf } from '../logic/state';
import { runStream, type Clock, type Fatal } from '../logic/stream';

/** The on-screen clock: the time in milliseconds, renewed every second. */
export function useNow(clock: Clock): number {
  const [now, setNow] = useState(() => clock.now());
  useEffect(() => {
    setNow(clock.now());
    return clock.every(TICK_MS, () => setNow(clock.now()));
  }, [clock]);
  return now;
}

/** One class's console: the stream, the state it feeds, the acknowledgement of the breakouts, and the commands. */
export function useClassConsole(api: ConsolePorts, classId: string, clock: Clock, newKey: NewKey, onFatal: (why: Fatal) => void) {
  const [state, dispatch] = useReducer(reduce, undefined, () => initialState(clock.now()));
  const inflight = useRef(new Set<string>());
  const latest = useRef(viewOf(state));
  latest.current = viewOf(state);
  const fatal = useRef(onFatal);
  fatal.current = onFatal;

  useEffect(() => {
    const abort = new AbortController();
    void runStream(api, classId, dispatch, clock, abort.signal, (why) => fatal.current(why));
    return () => abort.abort();
  }, [api, classId, clock]);

  const hasView = latest.current !== null;
  useEffect(() => {
    const beat = (): void => {
      const view = latest.current;
      if (view === null) return;
      for (const room of heartbeatTargets(view)) {
        api.command(classId, { name: 'ack', room }, newKey()).then(
          () => dispatch({ type: 'heartbeat', ok: true }),
          (error: unknown) => {
            if (isSignedOut(error)) fatal.current('signedOut');
            dispatch({ type: 'heartbeat', ok: false });
          },
        );
      }
    };
    beat(); // at once: a breakout opens only on a current acknowledgement
    return clock.every(ACK_EVERY_S * 1000, beat);
  }, [api, classId, clock, newKey, hasView]);

  const send = useCallback(
    async (request: CommandRequest): Promise<boolean> => {
      const target = targetOf(request);
      if (inflight.current.has(target)) return false; // a second press of the same button is not a second command
      inflight.current.add(target);
      dispatch({ type: 'sent', request });
      try {
        await api.command(classId, request, newKey());
        dispatch({ type: 'done', request });
        return true;
      } catch (error) {
        if (isSignedOut(error)) fatal.current('signedOut');
        dispatch({ type: 'failed', request, error });
        return false;
      } finally {
        inflight.current.delete(target);
      }
    },
    [api, classId, newKey],
  );

  return { state, view: viewOf(state), send, dispatch };
}
