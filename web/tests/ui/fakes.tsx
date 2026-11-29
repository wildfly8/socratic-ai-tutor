import { act } from '@testing-library/react';
import type { ScreenView } from '../../src/screen/controller';
import type { Phase } from '../../src/screen/state';
import type { ScreenPorts } from '../../src/ui/TalkScreen';

export const LIVE: readonly Phase[] = ['listening', 'thinking', 'speaking'];

export function viewFor(phase: Phase, extra: Partial<ScreenView> = {}): ScreenView {
  const live = LIVE.includes(phase);
  return {
    phase,
    micOpen: live,
    talkEnabled: live,
    talkHeld: false,
    picture: null,
    retry: phase === 'offline' ? { attempt: 1, gaveUp: false } : null,
    ...extra,
  };
}

/** A controller that the test drives by hand: it records what the screen asks of it and shows the view the test sets. */
export function fakePorts(initial: ScreenView = viewFor('idle')): {
  ports: ScreenPorts;
  calls: string[];
  set: (view: ScreenView) => void;
  level: (value: number) => void;
  levelListeners: () => number;
} {
  let view = initial;
  const listeners = new Set<() => void>();
  const levelListeners = new Set<(level: number) => void>();
  const calls: string[] = [];
  const ports: ScreenPorts = {
    subscribe: (listener) => {
      listeners.add(listener);
      return () => {
        listeners.delete(listener);
      };
    },
    getView: () => view,
    subscribeLevel: (listener) => {
      levelListeners.add(listener);
      return () => {
        levelListeners.delete(listener);
      };
    },
    start: () => void calls.push('start'),
    retry: () => void calls.push('retry'),
    talkDown: () => void calls.push('down'),
    talkUp: () => void calls.push('up'),
  };
  return {
    ports,
    calls,
    set: (next) => {
      view = next;
      act(() => listeners.forEach((listener) => listener()));
    },
    level: (value) => levelListeners.forEach((listener) => listener(value)),
    levelListeners: () => levelListeners.size,
  };
}
