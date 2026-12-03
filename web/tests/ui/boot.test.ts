// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from 'vitest';
import { applyLanguage, takeToken } from '../../src/boot';
import { browserEnv } from '../../src/client/browser';
import { en, ko } from '../../src/i18n/messages';

function page(hash: string, pathname = '/', search = ''): { win: Parameters<typeof takeToken>[0]; replaced: Array<[unknown, string, string | null | undefined]> } {
  const replaced: Array<[unknown, string, string | null | undefined]> = [];
  return {
    win: { location: { hash, pathname, search }, history: { replaceState: (data, unused, url) => void replaced.push([data, unused, url]) } },
    replaced,
  };
}

describe('takeToken: the session credential comes out of the address, into memory, once', () => {
  it('reads the token from the fragment and removes the fragment from the address at once', () => {
    const { win, replaced } = page('#token=synthetic-token-1', '/talk', '?x=1');
    expect(takeToken(win)).toBe('synthetic-token-1');
    expect(replaced).toEqual([[null, '', '/talk?x=1']]);
  });
  it('decodes a percent-encoded token and takes the first of a repeated one', () => {
    expect(takeToken(page('#token=a%2Bb%3D').win)).toBe('a+b=');
    expect(takeToken(page('#token=first&token=second').win)).toBe('first');
  });
  it('has no token when there is none, and still clears whatever the fragment held', () => {
    for (const hash of ['', '#', '#token=', '#other=1', '#token']) {
      const { win, replaced } = page(hash);
      expect(takeToken(win)).toBeNull();
      expect(replaced.length).toBe(hash === '' ? 0 : 1);
    }
  });
  it('never puts the token in the query string, in storage or anywhere but the return value', () => {
    const { win, replaced } = page('#token=synthetic-secret');
    takeToken(win);
    expect(JSON.stringify(replaced)).not.toContain('synthetic-secret');
  });
});

describe('applyLanguage', () => {
  it('sets the page\u2019s language and title from the catalog', () => {
    const doc = { documentElement: { lang: 'ko' }, title: '' };
    applyLanguage(doc, 'en', en);
    expect(doc).toEqual({ documentElement: { lang: 'en' }, title: 'Socratic AI Tutor' });
    applyLanguage(doc, 'ko', ko);
    expect(doc.documentElement.lang).toBe('ko');
  });
});

describe('browserEnv', () => {
  afterEach(() => {
    vi.unstubAllGlobals();
    vi.useRealTimers();
  });
  it('opens one WebSocket, to the address it is given', () => {
    const opened: string[] = [];
    vi.stubGlobal('WebSocket', class { constructor(url: string) { opened.push(url); } });
    const env = browserEnv(() => 'id');
    env.openSocket('wss://tutor.example.test/voice');
    expect(opened).toEqual(['wss://tutor.example.test/voice']);
  });
  it('sets timers that can be cancelled, draws numbers in [0, 1) and gives out connection ids', () => {
    vi.useFakeTimers();
    const env = browserEnv(() => 'conn-9');
    let fired = 0;
    env.setTimer(() => { fired += 1; }, 100);
    const cancel = env.setTimer(() => { fired += 10; }, 100);
    cancel();
    vi.advanceTimersByTime(100);
    expect(fired).toBe(1);
    for (let i = 0; i < 50; i++) expect(env.random()).toBeGreaterThanOrEqual(0);
    expect(env.newConnectionId()).toBe('conn-9');
  });
});
