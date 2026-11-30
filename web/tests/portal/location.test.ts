import { describe, expect, it } from 'vitest';
import { browserLocation } from '../../src/portal/location';

/** A window that holds an address and the listeners of its fragment's changes. */
function fakeWindow(hash = '') {
  const listeners = new Map<string, Set<() => void>>();
  return {
    location: { hash },
    listeners,
    addEventListener(type: 'hashchange', listener: () => void) {
      listeners.set(type, (listeners.get(type) ?? new Set()).add(listener));
    },
    removeEventListener(type: 'hashchange', listener: () => void) {
      listeners.get(type)?.delete(listener);
    },
    fire() {
      listeners.get('hashchange')?.forEach((listener) => listener());
    },
  };
}

describe('the address as a port', () => {
  it('reads the fragment of the window and writes it back', () => {
    const win = fakeWindow('#/children/c1');
    const place = browserLocation(win);
    expect(place.getHash()).toBe('#/children/c1');
    place.setHash('#/notice');
    expect(win.location.hash).toBe('#/notice');
    expect(place.getHash()).toBe('#/notice');
  });
  it('tells a listener when the fragment changes, until it is told to stop', () => {
    const win = fakeWindow();
    const place = browserLocation(win);
    let heard = 0;
    const stop = place.subscribe(() => {
      heard += 1;
    });
    win.fire();
    win.fire();
    expect(heard).toBe(2);
    stop();
    win.fire();
    expect(heard).toBe(2);
    expect(win.listeners.get('hashchange')?.size).toBe(0);
  });
  it('listens to the change of the fragment and to nothing else', () => {
    const win = fakeWindow();
    browserLocation(win).subscribe(() => undefined);
    expect([...win.listeners.keys()]).toEqual(['hashchange']);
  });
});
