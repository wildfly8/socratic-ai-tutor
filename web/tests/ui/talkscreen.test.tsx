// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, describe, expect, it } from 'vitest';
import { en, ko } from '../../src/i18n/messages';
import { PHASES } from '../../src/screen/state';
import { pictureUrl } from '../../src/ui/PictureCard';
import { TalkScreen } from '../../src/ui/TalkScreen';
import { LIVE, fakePorts, viewFor } from './fakes';

afterEach(cleanup);

describe('the start of a lesson', () => {
  it('shows one big button, with no word on it, and starts on a tap', () => {
    const { ports, calls } = fakePorts(viewFor('idle'));
    render(<TalkScreen controller={ports} catalog={ko} />);
    const start = screen.getByTestId('start');
    expect(start.textContent).toBe('');
    expect(start.getAttribute('aria-label')).toBe(ko.start);
    expect(screen.queryByTestId('talk')).toBeNull();
    fireEvent.click(start);
    expect(calls).toEqual(['start']);
    expect(screen.getByTestId('mic-indicator').dataset['open']).toBe('false');
  });
  it('shows no button while it connects', () => {
    const { ports } = fakePorts(viewFor('connecting'));
    render(<TalkScreen controller={ports} catalog={ko} />);
    expect(screen.queryByRole('button')).toBeNull();
    expect(screen.getByTestId('status').textContent).toBe(ko.statusConnecting);
  });
});

describe('the live lesson', () => {
  for (const phase of LIVE) {
    it(`${phase}: the microphone indicator is lit, the talk button is there, and the state is named for assistive technology`, () => {
      const { ports } = fakePorts(viewFor(phase));
      const { container } = render(<TalkScreen controller={ports} catalog={ko} />);
      expect(container.querySelector('main')?.getAttribute('data-phase')).toBe(phase);
      const mic = screen.getByTestId('mic-indicator');
      expect(mic.dataset['open']).toBe('true');
      expect(mic.getAttribute('aria-label')).toBe(ko.micOn);
      const talk = screen.getByTestId('talk') as HTMLButtonElement;
      expect(talk.disabled).toBe(false);
      expect(talk.textContent).toBe('');
      expect(talk.getAttribute('aria-label')).toBe(ko.talk);
      expect(screen.getByTestId('status').getAttribute('aria-live')).toBe('polite');
      expect(screen.queryByTestId('start')).toBeNull();
    });
  }
  it('names each state in the language of the catalog', () => {
    const { ports } = fakePorts(viewFor('listening'));
    const korean = render(<TalkScreen controller={ports} catalog={ko} />);
    expect(screen.getByTestId('status').textContent).toBe(ko.statusListening);
    korean.unmount();
    render(<TalkScreen controller={ports} catalog={en} />);
    expect(screen.getByTestId('status').textContent).toBe(en.statusListening);
  });
  it('follows the controller when the phase changes', () => {
    const rig = fakePorts(viewFor('listening'));
    const { container } = render(<TalkScreen controller={rig.ports} catalog={ko} />);
    for (const phase of ['thinking', 'speaking', 'listening'] as const) {
      rig.set(viewFor(phase));
      expect(container.querySelector('main')?.getAttribute('data-phase')).toBe(phase);
      expect(screen.getByTestId('status').textContent).toBe(ko[`status${phase[0]!.toUpperCase()}${phase.slice(1)}` as 'statusListening']);
    }
  });
});

describe('the microphone indicator', () => {
  it('is dark and crossed out when the microphone is closed, in every phase that closes it', () => {
    for (const phase of PHASES.filter((p) => !LIVE.includes(p))) {
      const { ports } = fakePorts(viewFor(phase));
      const { unmount } = render(<TalkScreen controller={ports} catalog={ko} />);
      const mic = screen.getByTestId('mic-indicator');
      expect(mic.dataset['open']).toBe('false');
      expect(mic.getAttribute('aria-label')).toBe(ko.micOff);
      expect(mic.querySelector('.icon-slash')).not.toBeNull();
      unmount();
    }
  });
  it('shows the level of what the tablet hears while it is open, and not when it is closed', () => {
    const rig = fakePorts(viewFor('listening'));
    render(<TalkScreen controller={rig.ports} catalog={ko} />);
    const mic = screen.getByTestId('mic-indicator');
    expect(rig.levelListeners()).toBe(1);
    rig.level(0.62);
    expect(mic.style.getPropertyValue('--level')).toBe('0.62');
    rig.set(viewFor('offline'));
    expect(rig.levelListeners()).toBe(0);
    expect(mic.style.getPropertyValue('--level')).toBe('0');
  });
});

describe('the tap-to-talk button', () => {
  it('says down on a press and up on the release', () => {
    const { ports, calls } = fakePorts(viewFor('listening'));
    render(<TalkScreen controller={ports} catalog={ko} />);
    const talk = screen.getByTestId('talk');
    fireEvent.pointerDown(talk, { pointerId: 1, pointerType: 'touch', button: 0 });
    fireEvent.pointerUp(talk, { pointerId: 1, pointerType: 'touch', button: 0 });
    expect(calls).toEqual(['down', 'up']);
  });
  it('lets go when the system cancels the touch, when the pointer is lost and when focus goes', () => {
    for (const release of [(t: HTMLElement) => fireEvent.pointerCancel(t), (t: HTMLElement) => fireEvent.blur(t), (t: HTMLElement) => fireEvent.lostPointerCapture(t)]) {
      const { ports, calls } = fakePorts(viewFor('listening'));
      const { unmount } = render(<TalkScreen controller={ports} catalog={ko} />);
      const talk = screen.getByTestId('talk');
      fireEvent.pointerDown(talk, { pointerId: 2, pointerType: 'touch' });
      release(talk);
      expect(calls).toEqual(['down', 'up']);
      unmount();
    }
  });
  it('ignores the right button of a mouse', () => {
    const { ports, calls } = fakePorts(viewFor('listening'));
    render(<TalkScreen controller={ports} catalog={ko} />);
    fireEvent.pointerDown(screen.getByTestId('talk'), { pointerId: 3, pointerType: 'mouse', button: 2 });
    expect(calls).toEqual([]);
  });
  it('works from the keyboard with space or enter, once per press', () => {
    for (const key of [' ', 'Enter']) {
      const { ports, calls } = fakePorts(viewFor('listening'));
      const { unmount } = render(<TalkScreen controller={ports} catalog={ko} />);
      const talk = screen.getByTestId('talk');
      fireEvent.keyDown(talk, { key });
      fireEvent.keyDown(talk, { key, repeat: true });
      fireEvent.keyUp(talk, { key });
      expect(calls).toEqual(['down', 'up']);
      unmount();
    }
    const { ports, calls } = fakePorts(viewFor('listening'));
    render(<TalkScreen controller={ports} catalog={ko} />);
    fireEvent.keyDown(screen.getByTestId('talk'), { key: 'a' });
    expect(calls).toEqual([]);
  });
  it('does not open the system menu on a long press', () => {
    const { ports } = fakePorts(viewFor('listening'));
    render(<TalkScreen controller={ports} catalog={ko} />);
    expect(fireEvent.contextMenu(screen.getByTestId('talk'))).toBe(false); // preventDefault was called
  });
  it('says that it is pressed while it is held', () => {
    const rig = fakePorts(viewFor('listening'));
    render(<TalkScreen controller={rig.ports} catalog={ko} />);
    expect(screen.getByTestId('talk').getAttribute('aria-pressed')).toBe('false');
    rig.set(viewFor('listening', { talkHeld: true }));
    expect(screen.getByTestId('talk').getAttribute('aria-pressed')).toBe('true');
  });
});

describe('what a grown-up must read', () => {
  it('fenced: says that the lesson continues on another tablet, closes everything and offers no way back', () => {
    const { ports } = fakePorts(viewFor('fenced'));
    const { container } = render(<TalkScreen controller={ports} catalog={ko} />);
    expect(screen.getByTestId('notice').textContent).toBe('이 수업은 다른 태블릿에서 계속되고 있어요');
    expect(container.querySelector('main')?.getAttribute('data-phase')).toBe('fenced');
    expect(screen.queryByRole('button')).toBeNull();
    expect(screen.getByTestId('mic-indicator').dataset['open']).toBe('false');
  });
  it('fenced, in English', () => {
    const { ports } = fakePorts(viewFor('fenced'));
    render(<TalkScreen controller={ports} catalog={en} />);
    expect(screen.getByTestId('notice').textContent).toBe('This lesson is continuing on another tablet');
  });
  it('offline: says that it is reconnecting and offers no button while it is trying', () => {
    const { ports } = fakePorts(viewFor('offline'));
    render(<TalkScreen controller={ports} catalog={ko} />);
    expect(screen.getByTestId('notice').textContent).toBe(ko.offline);
    expect(screen.queryByRole('button')).toBeNull();
  });
  it('offline, given up: asks a grown-up and offers to try again', () => {
    const { ports, calls } = fakePorts(viewFor('offline', { retry: { attempt: 10, gaveUp: true } }));
    render(<TalkScreen controller={ports} catalog={ko} />);
    expect(screen.getByTestId('notice').textContent).toBe(ko.offlineGaveUp);
    const retry = screen.getByTestId('retry');
    expect(retry.textContent).toBe('');
    fireEvent.click(retry);
    expect(calls).toEqual(['retry']);
  });
  it('blocked: says the microphone is not available and offers to try again', () => {
    const { ports, calls } = fakePorts(viewFor('blocked'));
    render(<TalkScreen controller={ports} catalog={en} />);
    expect(screen.getByTestId('notice').textContent).toBe(en.blocked);
    fireEvent.click(screen.getByTestId('retry'));
    expect(calls).toEqual(['retry']);
  });
  it('ended: says that the lesson is over and offers nothing', () => {
    const { ports } = fakePorts(viewFor('ended'));
    render(<TalkScreen controller={ports} catalog={ko} />);
    expect(screen.getByTestId('notice').textContent).toBe(ko.ended);
    expect(screen.queryByRole('button')).toBeNull();
  });
});

describe('the picture card', () => {
  it('shows the picture of the current word from the page’s own origin, with no caption', () => {
    const { ports } = fakePorts(viewFor('speaking', { picture: 'apple-1' }));
    render(<TalkScreen controller={ports} catalog={ko} />);
    const card = screen.getByTestId('picture-card');
    const image = card.querySelector('img');
    expect(image?.getAttribute('src')).toBe('/pictures/apple-1');
    expect(image?.getAttribute('alt')).toBe(''); // the tutor says the word; the card must not write it
    expect(card.textContent).toBe('');
    expect(card.getAttribute('aria-label')).toBe(ko.pictureCard);
    expect(card.querySelector('figcaption')).toBeNull();
  });
  it('appears and goes with what the gateway displays', () => {
    const rig = fakePorts(viewFor('speaking'));
    render(<TalkScreen controller={rig.ports} catalog={ko} />);
    expect(screen.queryByTestId('picture-card')).toBeNull();
    rig.set(viewFor('speaking', { picture: 'apple-1' }));
    expect(screen.getByTestId('picture-card')).not.toBeNull();
    rig.set(viewFor('speaking', { picture: 'pear-2' }));
    expect(screen.getByTestId('picture-card').querySelector('img')?.getAttribute('src')).toBe('/pictures/pear-2');
    rig.set(viewFor('speaking', { picture: null }));
    expect(screen.queryByTestId('picture-card')).toBeNull();
  });
  it('shows an empty frame when the picture cannot be loaded, and tries the next picture afresh', () => {
    const rig = fakePorts(viewFor('speaking', { picture: 'apple-1' }));
    render(<TalkScreen controller={rig.ports} catalog={ko} />);
    fireEvent.error(screen.getByTestId('picture-card').querySelector('img')!);
    expect(screen.getByTestId('picture-empty')).not.toBeNull();
    expect(screen.getByTestId('picture-card').querySelector('img')).toBeNull();
    rig.set(viewFor('speaking', { picture: 'pear-2' }));
    expect(screen.getByTestId('picture-card').querySelector('img')).not.toBeNull();
  });
  it('builds an address only for an id that names a picture, on the page’s own origin', () => {
    expect(pictureUrl('apple-1')).toBe('/pictures/apple-1');
    expect(pictureUrl('a.b_c-D9')).toBe('/pictures/a.b_c-D9');
    for (const folder of ['.', '..', '...']) expect(pictureUrl(folder)).toBeNull();
    expect(pictureUrl('a/b')).toBe('/pictures/a%2Fb'); // never a path of its own
    expect(pictureUrl('x')?.startsWith('/')).toBe(true);
    expect(pictureUrl('x')?.startsWith('//')).toBe(false);
  });
  it('shows an empty frame, not a request, for an id that names a folder', () => {
    const { ports } = fakePorts(viewFor('speaking', { picture: '..' }));
    render(<TalkScreen controller={ports} catalog={ko} />);
    expect(screen.getByTestId('picture-card').querySelector('img')).toBeNull();
    expect(screen.getByTestId('picture-empty')).not.toBeNull();
  });
});

describe('the screen needs no reading', () => {
  it('has no text on any button, in any phase: pictures only', () => {
    for (const phase of PHASES) {
      const { ports } = fakePorts(viewFor(phase, phase === 'offline' ? { retry: { attempt: 10, gaveUp: true } } : {}));
      const { unmount } = render(<TalkScreen controller={ports} catalog={ko} />);
      for (const button of screen.queryAllByRole('button')) {
        expect(button.textContent).toBe('');
        expect(button.getAttribute('aria-label')).toMatch(/\S/);
      }
      unmount();
    }
  });
  it('makes every picture decorative: the buttons and the character carry no text of their own', () => {
    const { ports } = fakePorts(viewFor('speaking'));
    const { container } = render(<TalkScreen controller={ports} catalog={ko} />);
    expect(container.querySelectorAll('svg text, svg title, svg tspan').length).toBe(0);
    for (const svg of container.querySelectorAll('svg')) expect(svg.getAttribute('aria-hidden') === 'true' || svg.closest('[role="img"]') !== null).toBe(true);
  });
});
