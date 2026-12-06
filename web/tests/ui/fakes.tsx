import { act } from '@testing-library/react';
import type { ScreenView, SubmitResult, WindowSetting } from '../../src/screen/controller';
import type { Activity, Phase } from '../../src/screen/state';
import type { ScreenPorts } from '../../src/ui/TalkScreen';

export const LIVE: readonly Phase[] = ['listening', 'thinking', 'speaking'];

/** The view that the controller gives in a phase, as the controller gives it; a test changes what it is about. */
export function viewFor(phase: Phase, extra: Partial<ScreenView> = {}): ScreenView {
  const live = LIVE.includes(phase);
  const connected = live || phase === 'blocked';
  return {
    phase,
    activity: live ? (phase as Activity) : phase === 'blocked' ? 'listening' : null,
    micOpen: live,
    talkEnabled: live,
    talkHeld: false,
    typedEnabled: connected,
    stopEnabled: connected,
    stopping: false,
    retry: phase === 'offline' ? { attempt: 1, gaveUp: false } : null,
    transcript: [],
    windowChoice: null,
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
  answer: (result: SubmitResult) => void;
} {
  let view = initial;
  let result: SubmitResult = 'sent';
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
    submitText: (text, pasted) => {
      calls.push(`submit:${JSON.stringify(text)}:${pasted}`);
      return result;
    },
    stop: () => void calls.push('stop'),
    chooseWindow: (setting: WindowSetting) => void calls.push(`window:${setting}`),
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
    answer: (next) => {
      result = next;
    },
  };
}
