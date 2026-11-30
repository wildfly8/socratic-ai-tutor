import { useCallback, useEffect, useRef, useState, type DependencyList } from 'react';

export type Loaded<T> = { status: 'loading' } | { status: 'ready'; data: T } | { status: 'failed'; error: unknown };

const sameDeps = (a: readonly unknown[], b: readonly unknown[]): boolean => a.length === b.length && a.every((value, index) => Object.is(value, b[index]));

/**
 * Loads what a screen shows. It starts again, from `loading`, when `deps` change, and in the very render in which they change: what was
 * loaded for other `deps` is never shown as the answer for these (a screen that changed its language would show the old report with new
 * dates for a moment). `reload` asks again without clearing what is shown (a screen that changed something reads the new state without
 * going blank); an answer that comes after the screen moved on is dropped. A failure is handed to `onError` (the portal signs out when
 * the session is gone) and kept for the screen to word.
 */
export function useLoad<T>(load: () => Promise<T>, deps: DependencyList, onError: (error: unknown) => void): { state: Loaded<T>; reload: () => void } {
  const [held, setHeld] = useState<{ deps: readonly unknown[]; value: Loaded<T> }>({ deps, value: { status: 'loading' } });
  const generation = useRef(0);
  const loader = useRef(load);
  loader.current = load;
  const failure = useRef(onError);
  failure.current = onError;
  const latest = useRef(deps);
  latest.current = deps;

  const run = useCallback((silent: boolean) => {
    const mine = ++generation.current;
    const at = latest.current;
    if (!silent) setHeld({ deps: at, value: { status: 'loading' } });
    loader.current().then(
      (data) => {
        if (generation.current === mine) setHeld({ deps: at, value: { status: 'ready', data } });
      },
      (error: unknown) => {
        if (generation.current !== mine) return;
        failure.current(error);
        setHeld({ deps: at, value: { status: 'failed', error } });
      },
    );
  }, []);

  useEffect(() => {
    run(false);
    return () => {
      generation.current += 1; // whatever is still on its way is not for this screen any more
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [run, ...deps]);

  const state: Loaded<T> = sameDeps(held.deps, deps) ? held.value : { status: 'loading' };
  return { state, reload: useCallback(() => run(true), [run]) };
}
