// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, within } from '@testing-library/react';
import { afterEach, describe, expect, it } from 'vitest';
import { MESSAGE_KEYS, en, type Catalog } from '../../src/i18n/messages';
import type { TranscriptEntry } from '../../src/screen/transcript';
import { PHASES } from '../../src/screen/state';
import { TalkScreen } from '../../src/ui/TalkScreen';
import { LIVE, fakePorts, viewFor } from './fakes';

afterEach(cleanup);

const button = (name: string): HTMLElement => screen.getByRole('button', { name });
const queryButton = (name: string): HTMLElement | null => screen.queryByRole('button', { name });
const type = (text: string): HTMLTextAreaElement => {
  const field = screen.getByTestId('typed-text') as HTMLTextAreaElement;
  fireEvent.change(field, { target: { value: text } });
  return field;
};

describe('the start of a lesson', () => {
  it('shows one button, with its name written on it, and starts on a click', () => {
    const { ports, calls } = fakePorts(viewFor('idle'));
    render(<TalkScreen controller={ports} catalog={en} />);
    const start = screen.getByTestId('start');
    expect(start.textContent).toBe(en.start);
    expect(screen.getAllByRole('button')).toEqual([start]);
    fireEvent.click(start);
    expect(calls).toEqual(['start']);
    expect(screen.getByTestId('mic-indicator').dataset['open']).toBe('false');
    expect(screen.getByTestId('status').textContent).toBe(en.statusIdle);
    expect(screen.queryByTestId('typed-form')).toBeNull(); // nothing to type to yet
  });
  it('shows no control while it connects, and a typed field that waits for the connection', () => {
    const { ports } = fakePorts(viewFor('connecting'));
    render(<TalkScreen controller={ports} catalog={en} />);
    expect(screen.getByTestId('status').textContent).toBe(en.statusConnecting);
    expect(screen.queryByTestId('start')).toBeNull();
    expect(screen.queryByTestId('talk')).toBeNull();
    expect(screen.queryByTestId('stop')).toBeNull();
    expect((screen.getByTestId('typed-text') as HTMLTextAreaElement).disabled).toBe(true);
    expect((screen.getByTestId('send') as HTMLButtonElement).disabled).toBe(true);
  });
});

describe('the live lesson', () => {
  for (const phase of LIVE) {
    it(`${phase}: the microphone indicator says it is on, the controls are there, and the state is named in words`, () => {
      const { ports } = fakePorts(viewFor(phase));
      const { container } = render(<TalkScreen controller={ports} catalog={en} />);
      const main = container.querySelector('main');
      expect(main?.getAttribute('data-phase')).toBe(phase);
      expect(main?.getAttribute('data-activity')).toBe(phase);
      const mic = screen.getByTestId('mic-indicator');
      expect(mic.dataset['open']).toBe('true');
      expect(mic.textContent).toBe(en.micOn);
      const talk = screen.getByTestId('talk') as HTMLButtonElement;
      expect(talk.disabled).toBe(false);
      expect(talk.textContent).toBe(en.talk);
      expect((screen.getByTestId('stop') as HTMLButtonElement).disabled).toBe(false);
      expect((screen.getByTestId('typed-text') as HTMLTextAreaElement).disabled).toBe(false);
      const status = screen.getByTestId('status');
      expect(status.getAttribute('aria-live')).toBe('polite');
      expect(status.getAttribute('role')).toBe('status');
      expect(status.textContent).toBe(en[`status${phase[0]!.toUpperCase()}${phase.slice(1)}` as 'statusListening']);
      expect(screen.queryByTestId('start')).toBeNull();
    });
  }
  it('follows the controller when the phase changes', () => {
    const rig = fakePorts(viewFor('listening'));
    const { container } = render(<TalkScreen controller={rig.ports} catalog={en} />);
    for (const phase of ['thinking', 'speaking', 'listening'] as const) {
      rig.set(viewFor(phase));
      expect(container.querySelector('main')?.getAttribute('data-phase')).toBe(phase);
      expect(screen.getByTestId('status').textContent).toBe(en[`status${phase[0]!.toUpperCase()}${phase.slice(1)}` as 'statusListening']);
    }
  });
  it('says that the lesson is ending, in place of the state, while Stop waits for an answer, and offers Stop once', () => {
    const { ports } = fakePorts(viewFor('thinking', { stopping: true, stopEnabled: false }));
    render(<TalkScreen controller={ports} catalog={en} />);
    expect(screen.getByTestId('status').textContent).toBe(en.stopping);
    expect((screen.getByTestId('stop') as HTMLButtonElement).disabled).toBe(true);
  });
});

describe('the microphone indicator', () => {
  it('says that the microphone is off, crossed out, in every phase that closes it', () => {
    for (const phase of PHASES.filter((p) => !LIVE.includes(p))) {
      const { ports } = fakePorts(viewFor(phase));
      const { unmount } = render(<TalkScreen controller={ports} catalog={en} />);
      const mic = screen.getByTestId('mic-indicator');
      expect(mic.dataset['open']).toBe('false');
      expect(mic.textContent).toBe(en.micOff);
      expect(mic.querySelector('.icon-slash')).not.toBeNull();
      unmount();
    }
  });
  it('shows the level of what the client hears while it is open, and not when it is closed', () => {
    const rig = fakePorts(viewFor('listening'));
    render(<TalkScreen controller={rig.ports} catalog={en} />);
    const ring = screen.getByTestId('mic-ring');
    expect(rig.levelListeners()).toBe(1);
    rig.level(0.62);
    expect(ring.style.getPropertyValue('--level')).toBe('0.62');
    rig.set(viewFor('offline'));
    expect(rig.levelListeners()).toBe(0);
    expect(ring.style.getPropertyValue('--level')).toBe('0');
  });
});

describe('hold to talk', () => {
  it('says down on a press and up on the release', () => {
    const { ports, calls } = fakePorts(viewFor('listening'));
    render(<TalkScreen controller={ports} catalog={en} />);
    const talk = screen.getByTestId('talk');
    fireEvent.pointerDown(talk, { pointerId: 1, pointerType: 'touch', button: 0 });
    fireEvent.pointerUp(talk, { pointerId: 1, pointerType: 'touch', button: 0 });
    expect(calls).toEqual(['down', 'up']);
  });
  it('lets go when the system cancels the touch, when the pointer is lost and when focus goes', () => {
    for (const release of [(t: HTMLElement) => fireEvent.pointerCancel(t), (t: HTMLElement) => fireEvent.blur(t), (t: HTMLElement) => fireEvent.lostPointerCapture(t)]) {
      const { ports, calls } = fakePorts(viewFor('listening'));
      const { unmount } = render(<TalkScreen controller={ports} catalog={en} />);
      const talk = screen.getByTestId('talk');
      fireEvent.pointerDown(talk, { pointerId: 2, pointerType: 'touch' });
      release(talk);
      expect(calls).toEqual(['down', 'up']);
      unmount();
    }
  });
  it('ignores the right button of a mouse', () => {
    const { ports, calls } = fakePorts(viewFor('listening'));
    render(<TalkScreen controller={ports} catalog={en} />);
    fireEvent.pointerDown(screen.getByTestId('talk'), { pointerId: 3, pointerType: 'mouse', button: 2 });
    expect(calls).toEqual([]);
  });
  it('works from the keyboard with space or enter, held, once per press', () => {
    for (const key of [' ', 'Enter']) {
      const { ports, calls } = fakePorts(viewFor('listening'));
      const { unmount } = render(<TalkScreen controller={ports} catalog={en} />);
      const talk = screen.getByTestId('talk');
      fireEvent.keyDown(talk, { key });
      fireEvent.keyDown(talk, { key, repeat: true });
      fireEvent.keyUp(talk, { key });
      expect(calls).toEqual(['down', 'up']);
      unmount();
    }
    const { ports, calls } = fakePorts(viewFor('listening'));
    render(<TalkScreen controller={ports} catalog={en} />);
    fireEvent.keyDown(screen.getByTestId('talk'), { key: 'a' });
    expect(calls).toEqual([]);
  });
  it('does not open the system menu on a long press', () => {
    const { ports } = fakePorts(viewFor('listening'));
    render(<TalkScreen controller={ports} catalog={en} />);
    expect(fireEvent.contextMenu(screen.getByTestId('talk'))).toBe(false); // preventDefault was called
  });
  it('says that it is pressed while it is held', () => {
    const rig = fakePorts(viewFor('listening'));
    render(<TalkScreen controller={rig.ports} catalog={en} />);
    expect(screen.getByTestId('talk').getAttribute('aria-pressed')).toBe('false');
    rig.set(viewFor('listening', { talkHeld: true }));
    expect(screen.getByTestId('talk').getAttribute('aria-pressed')).toBe('true');
  });
  it('is described by a sentence that is on the page, and is not offered where the microphone is closed', () => {
    const { ports } = fakePorts(viewFor('listening'));
    const { unmount } = render(<TalkScreen controller={ports} catalog={en} />);
    const help = document.getElementById(screen.getByTestId('talk').getAttribute('aria-describedby') ?? '');
    expect(help?.textContent).toBe(en.talkHelp);
    unmount();
    for (const phase of ['blocked', 'offline', 'idle'] as const) {
      const rig = fakePorts(viewFor(phase));
      const view = render(<TalkScreen controller={rig.ports} catalog={en} />);
      expect(screen.queryByTestId('talk')).toBeNull();
      view.unmount();
    }
  });
});

describe('typed input', () => {
  it('sends the message with the button and clears the field when it went', () => {
    const { ports, calls } = fakePorts(viewFor('listening'));
    render(<TalkScreen controller={ports} catalog={en} />);
    const field = type('I think the second premise is false.');
    fireEvent.click(screen.getByTestId('send'));
    expect(calls).toEqual(['submit:"I think the second premise is false.":false']);
    expect(field.value).toBe('');
    expect((screen.getByTestId('send') as HTMLButtonElement).disabled).toBe(true);
  });
  it('sends with Enter and starts a new line with Shift and Enter', () => {
    const { ports, calls } = fakePorts(viewFor('listening'));
    render(<TalkScreen controller={ports} catalog={en} />);
    const field = type('first line');
    expect(fireEvent.keyDown(field, { key: 'Enter', shiftKey: true })).toBe(true); // not prevented: the browser adds the line break
    expect(calls).toEqual([]);
    expect(fireEvent.keyDown(field, { key: 'Enter' })).toBe(false); // prevented: it sends instead
    expect(calls).toEqual(['submit:"first line":false']);
  });
  it('does not send on the Enter that confirms a composition', () => {
    const { ports, calls } = fakePorts(viewFor('listening'));
    render(<TalkScreen controller={ports} catalog={en} />);
    const field = type('composing');
    fireEvent.keyDown(field, { key: 'Enter', isComposing: true });
    expect(calls).toEqual([]);
  });
  it('sends the words whole, with the spaces and line breaks the learner typed', () => {
    const { ports, calls } = fakePorts(viewFor('thinking'));
    render(<TalkScreen controller={ports} catalog={en} />);
    type('  line one\nline two  ');
    fireEvent.click(screen.getByTestId('send'));
    expect(calls).toEqual([`submit:${JSON.stringify('  line one\nline two  ')}:false`]);
  });
  it('cannot send white space, which the gateway would refuse, and sends nothing on Enter either', () => {
    const { ports, calls } = fakePorts(viewFor('listening'));
    render(<TalkScreen controller={ports} catalog={en} />);
    const field = type('   \n');
    expect((screen.getByTestId('send') as HTMLButtonElement).disabled).toBe(true);
    fireEvent.keyDown(field, { key: 'Enter' });
    fireEvent.submit(screen.getByTestId('typed-form'));
    expect(calls).toEqual([]);
    expect(field.value).toBe('   \n'); // what the learner typed stays
  });
  it('holds the field to the limit of the gateway', () => {
    const { ports } = fakePorts(viewFor('listening'));
    render(<TalkScreen controller={ports} catalog={en} />);
    expect((screen.getByTestId('typed-text') as HTMLTextAreaElement).maxLength).toBe(2000);
  });
  it('says that some of it was pasted, or dropped in, however the learner then edits it, and not when it was all typed', () => {
    for (const bring of [
      (field: HTMLElement) => fireEvent.paste(field, { clipboardData: { getData: () => 'copied' } }),
      (field: HTMLElement) => fireEvent.drop(field, { dataTransfer: { getData: () => 'dropped' } }),
    ]) {
      const { ports, calls } = fakePorts(viewFor('listening'));
      const { unmount } = render(<TalkScreen controller={ports} catalog={en} />);
      const field = type('my own words ');
      bring(field);
      type('my own words and copied');
      fireEvent.click(screen.getByTestId('send'));
      expect(calls).toEqual(['submit:"my own words and copied":true']);
      unmount();
    }
    const { ports, calls } = fakePorts(viewFor('listening'));
    render(<TalkScreen controller={ports} catalog={en} />);
    type('all typed');
    fireEvent.click(screen.getByTestId('send'));
    expect(calls).toEqual(['submit:"all typed":false']);
  });
  it('says that it was pasted when the browser reports the insertion as a paste, and forgets a paste once the field is cleared', () => {
    const { ports, calls } = fakePorts(viewFor('listening'));
    render(<TalkScreen controller={ports} catalog={en} />);
    const field = screen.getByTestId('typed-text');
    fireEvent.input(field, { target: { value: 'pasted text' }, inputType: 'insertFromPaste' });
    fireEvent.click(screen.getByTestId('send'));
    expect(calls).toEqual(['submit:"pasted text":true']);
    fireEvent.input(field, { target: { value: 'pasted again' }, inputType: 'insertFromPaste' });
    fireEvent.change(field, { target: { value: '' } }); // the learner deletes it all
    type('typed afresh');
    fireEvent.click(screen.getByTestId('send'));
    expect(calls[1]).toBe('submit:"typed afresh":false');
  });
  it('keeps the draft, and says why, when the message did not go; and clears the problem when the learner edits', () => {
    const rig = fakePorts(viewFor('listening'));
    render(<TalkScreen controller={rig.ports} catalog={en} />);
    rig.answer('failed');
    const field = type('Hello there.');
    fireEvent.click(screen.getByTestId('send'));
    expect(field.value).toBe('Hello there.');
    const problem = screen.getByTestId('typed-problem');
    expect(problem.getAttribute('role')).toBe('alert');
    expect(problem.textContent).toBe(en.typeNotSent);
    expect(field.getAttribute('aria-describedby')).toContain('typed-problem');
    type('Hello there. Again.');
    expect(screen.queryByTestId('typed-problem')).toBeNull();
    rig.answer('text_too_long');
    fireEvent.click(screen.getByTestId('send'));
    expect(screen.getByTestId('typed-problem').textContent).toBe(en.typeTooLong);
    rig.answer('sent');
    fireEvent.click(screen.getByTestId('send'));
    expect(screen.queryByTestId('typed-problem')).toBeNull();
    expect((screen.getByTestId('typed-text') as HTMLTextAreaElement).value).toBe('');
  });
  it('keeps the draft through a lost connection and a return, and cannot send while the connection is down', () => {
    const rig = fakePorts(viewFor('listening'));
    render(<TalkScreen controller={rig.ports} catalog={en} />);
    type('A long thought I do not want to lose.');
    rig.set(viewFor('offline'));
    const field = screen.getByTestId('typed-text') as HTMLTextAreaElement;
    expect(field.disabled).toBe(true);
    expect(field.value).toBe('A long thought I do not want to lose.');
    expect((screen.getByTestId('send') as HTMLButtonElement).disabled).toBe(true);
    rig.set(viewFor('listening'));
    expect((screen.getByTestId('typed-text') as HTMLTextAreaElement).value).toBe('A long thought I do not want to lose.');
    expect((screen.getByTestId('send') as HTMLButtonElement).disabled).toBe(false);
  });
  it('has a visible label, and a help text that the field is described by', () => {
    const { ports } = fakePorts(viewFor('listening'));
    render(<TalkScreen controller={ports} catalog={en} />);
    const field = screen.getByLabelText(en.typeLabel);
    expect(field).toBe(screen.getByTestId('typed-text'));
    const help = document.getElementById('typed-help');
    expect(help?.textContent).toBe(en.typeHelp);
    expect(field.getAttribute('aria-describedby')).toContain('typed-help');
  });
  it('is there, and works, where the microphone is blocked', () => {
    const { ports, calls } = fakePorts(viewFor('blocked'));
    render(<TalkScreen controller={ports} catalog={en} />);
    type('I will type instead.');
    fireEvent.click(screen.getByTestId('send'));
    expect(calls).toEqual(['submit:"I will type instead.":false']);
  });
});

describe('Stop', () => {
  it('ends the lesson from the screen, in every state in which the connection is up', () => {
    for (const phase of [...LIVE, 'blocked'] as const) {
      const { ports, calls } = fakePorts(viewFor(phase));
      const { unmount } = render(<TalkScreen controller={ports} catalog={en} />);
      fireEvent.click(button(en.stop));
      expect(calls).toEqual(['stop']);
      unmount();
    }
  });
  it('is not there before the lesson, while it connects or is offline, or after it is over', () => {
    for (const phase of ['idle', 'connecting', 'offline', 'fenced', 'ended'] as const) {
      const { ports } = fakePorts(viewFor(phase));
      const { unmount } = render(<TalkScreen controller={ports} catalog={en} />);
      expect(queryButton(en.stop)).toBeNull();
      unmount();
    }
  });
});

describe('the transcript', () => {
  const entries: TranscriptEntry[] = [
    { speaker: 'tutor', id: 'e-1', text: 'What would count as a counterexample?', modality: null },
    { speaker: 'learner', id: 'u-1', text: 'A case where both premises hold.', modality: 'voice' },
    { speaker: 'learner', id: 'u-2', text: 'And the conclusion fails.', modality: 'typed' },
  ];

  it('is hidden until the learner shows it, and a button with a name and a state does it', () => {
    const { ports } = fakePorts(viewFor('listening', { transcript: entries }));
    render(<TalkScreen controller={ports} catalog={en} />);
    const toggle = screen.getByTestId('transcript-toggle');
    expect(toggle.textContent).toBe(en.transcript);
    expect(toggle.getAttribute('aria-expanded')).toBe('false');
    expect(screen.queryByTestId('transcript')).toBeNull();
    fireEvent.click(toggle);
    expect(toggle.getAttribute('aria-expanded')).toBe('true');
    expect(toggle.getAttribute('aria-controls')).toBe('transcript');
    expect(screen.getByTestId('transcript').id).toBe('transcript');
    fireEvent.click(toggle);
    expect(screen.queryByTestId('transcript')).toBeNull();
  });
  it('is a live region, so that a screen reader announces each line as it is added', () => {
    const { ports } = fakePorts(viewFor('listening', { transcript: entries }));
    render(<TalkScreen controller={ports} catalog={en} />);
    fireEvent.click(screen.getByTestId('transcript-toggle'));
    const log = screen.getByTestId('transcript');
    expect(log.getAttribute('role')).toBe('log');
    expect(log.getAttribute('aria-live')).toBe('polite');
    expect(log.getAttribute('aria-relevant')).toBe('additions');
    expect(log.getAttribute('aria-label')).toBe(en.transcript);
    expect(log.getAttribute('tabindex')).toBe('0'); // it can be reached and scrolled by keyboard
  });
  it('shows both sides in order, each with who said it, and marks what was typed', () => {
    const { ports } = fakePorts(viewFor('listening', { transcript: entries }));
    render(<TalkScreen controller={ports} catalog={en} />);
    fireEvent.click(screen.getByTestId('transcript-toggle'));
    const turns = within(screen.getByTestId('transcript')).getAllByRole('listitem');
    expect(turns.map((turn) => turn.querySelector('.who')?.textContent)).toEqual([en.speakerTutor, en.speakerLearner, en.speakerLearner]);
    expect(turns.map((turn) => turn.querySelector('.said')?.textContent)).toEqual(entries.map((entry) => entry.text));
    expect(turns.map((turn) => turn.querySelector('.how')?.textContent ?? null)).toEqual([null, null, en.viaTyped]);
    expect(turns.map((turn) => turn.getAttribute('data-speaker'))).toEqual(['tutor', 'learner', 'learner']);
  });
  it('says that nothing has been said yet, in the region that will hold the first line', () => {
    const { ports } = fakePorts(viewFor('listening'));
    render(<TalkScreen controller={ports} catalog={en} />);
    fireEvent.click(screen.getByTestId('transcript-toggle'));
    expect(screen.getByTestId('transcript-empty').textContent).toBe(en.transcriptEmpty);
    expect(screen.getByTestId('transcript').getAttribute('role')).toBe('log');
  });
  it('follows the controller as lines are added', () => {
    const rig = fakePorts(viewFor('listening'));
    render(<TalkScreen controller={rig.ports} catalog={en} />);
    fireEvent.click(screen.getByTestId('transcript-toggle'));
    rig.set(viewFor('listening', { transcript: entries.slice(0, 1) }));
    expect(within(screen.getByTestId('transcript')).getAllByRole('listitem').length).toBe(1);
    rig.set(viewFor('listening', { transcript: entries }));
    expect(within(screen.getByTestId('transcript')).getAllByRole('listitem').length).toBe(3);
  });
  it('shows words as text, never as markup', () => {
    const hostile: TranscriptEntry[] = [{ speaker: 'learner', id: 'u-1', text: '<img src=x onerror="alert(1)"> <b>bold</b>', modality: 'typed' }];
    const { ports } = fakePorts(viewFor('listening', { transcript: hostile }));
    const { container } = render(<TalkScreen controller={ports} catalog={en} />);
    fireEvent.click(screen.getByTestId('transcript-toggle'));
    expect(container.querySelector('img')).toBeNull();
    expect(container.querySelector('b')).toBeNull();
    expect(container.querySelector('.said')?.textContent).toBe(hostile[0]!.text);
  });
  it('is offered once the lesson has begun, or when there is something in it, and stays after the lesson has ended', () => {
    const idle = fakePorts(viewFor('idle'));
    const first = render(<TalkScreen controller={idle.ports} catalog={en} />);
    expect(screen.queryByTestId('transcript-toggle')).toBeNull();
    first.unmount();
    const ended = fakePorts(viewFor('ended', { transcript: entries }));
    render(<TalkScreen controller={ended.ports} catalog={en} />);
    fireEvent.click(screen.getByTestId('transcript-toggle'));
    expect(within(screen.getByTestId('transcript')).getAllByRole('listitem').length).toBe(3);
  });
});

describe('what the learner must read', () => {
  it('fenced: says that the lesson continues in another window, closes everything and offers no way back', () => {
    const { ports } = fakePorts(viewFor('fenced'));
    const { container } = render(<TalkScreen controller={ports} catalog={en} />);
    expect(screen.getByTestId('notice').textContent).toBe(en.fenced);
    expect(container.querySelector('main')?.getAttribute('data-phase')).toBe('fenced');
    expect(screen.queryByTestId('start')).toBeNull();
    expect(screen.queryByTestId('retry')).toBeNull();
    expect(screen.queryByTestId('talk')).toBeNull();
    expect(screen.queryByTestId('typed-form')).toBeNull();
    expect(screen.getByTestId('mic-indicator').dataset['open']).toBe('false');
  });
  it('offline: says that it is reconnecting and offers no button while it is trying', () => {
    const { ports } = fakePorts(viewFor('offline'));
    render(<TalkScreen controller={ports} catalog={en} />);
    expect(screen.getByTestId('notice').textContent).toBe(en.offline);
    expect(screen.queryByTestId('retry')).toBeNull();
    expect(screen.queryByTestId('stop')).toBeNull();
  });
  it('offline, given up: says so and offers to try again', () => {
    const { ports, calls } = fakePorts(viewFor('offline', { retry: { attempt: 10, gaveUp: true } }));
    render(<TalkScreen controller={ports} catalog={en} />);
    expect(screen.getByTestId('notice').textContent).toBe(en.offlineGaveUp);
    const retry = screen.getByTestId('retry');
    expect(retry.textContent).toBe(en.retry);
    fireEvent.click(retry);
    expect(calls).toEqual(['retry']);
  });
  it('blocked: says that the microphone is not available, offers typing, Stop and a try again for the microphone', () => {
    const { ports, calls } = fakePorts(viewFor('blocked'));
    render(<TalkScreen controller={ports} catalog={en} />);
    expect(screen.getByTestId('notice').textContent).toBe(en.blocked);
    expect(screen.getByTestId('mic-indicator').dataset['open']).toBe('false');
    expect(screen.getByTestId('retry').textContent).toBe(en.retryMic);
    fireEvent.click(screen.getByTestId('retry'));
    expect(calls).toEqual(['retry']);
    expect((screen.getByTestId('typed-text') as HTMLTextAreaElement).disabled).toBe(false);
    expect(screen.getByTestId('stop')).not.toBeNull();
    expect(screen.queryByTestId('talk')).toBeNull();
  });
  it('blocked: still says what the tutor is doing when it is thinking or speaking, and says nothing of listening', () => {
    const quiet = fakePorts(viewFor('blocked', { activity: 'listening' }));
    const first = render(<TalkScreen controller={quiet.ports} catalog={en} />);
    expect(screen.queryByTestId('status')).toBeNull();
    first.unmount();
    for (const activity of ['thinking', 'speaking'] as const) {
      const { ports } = fakePorts(viewFor('blocked', { activity }));
      const view = render(<TalkScreen controller={ports} catalog={en} />);
      expect(screen.getByTestId('status').textContent).toBe(en[activity === 'thinking' ? 'statusThinking' : 'statusSpeaking']);
      view.unmount();
    }
  });
  it('ended: says that the lesson has ended and offers nothing but the transcript', () => {
    const { ports } = fakePorts(viewFor('ended'));
    render(<TalkScreen controller={ports} catalog={en} />);
    expect(screen.getByTestId('notice').textContent).toBe(en.ended);
    expect(screen.getAllByRole('button').map((b) => b.textContent)).toEqual([en.transcript]);
  });
  it('announces a notice politely, as a status', () => {
    for (const phase of ['offline', 'blocked', 'fenced', 'ended'] as const) {
      const { ports } = fakePorts(viewFor(phase));
      const { unmount } = render(<TalkScreen controller={ports} catalog={en} />);
      const notice = screen.getByTestId('notice');
      expect(notice.getAttribute('role')).toBe('status');
      expect(notice.getAttribute('aria-live')).toBe('polite');
      unmount();
    }
  });
});

describe('the silence window the learner may choose', () => {
  it('is not offered unless the account holds the choice', () => {
    const { ports } = fakePorts(viewFor('listening'));
    render(<TalkScreen controller={ports} catalog={en} />);
    expect(screen.queryByTestId('window-selector')).toBeNull();
  });
  it('offers quick, standard and patient as a group of radio buttons, shows the current one and tells the controller the choice', () => {
    const { ports, calls } = fakePorts(viewFor('listening', { windowChoice: { current: 'standard' } }));
    render(<TalkScreen controller={ports} catalog={en} />);
    const group = screen.getByRole('group', { name: en.windowLabel });
    const radios = within(group).getAllByRole('radio') as HTMLInputElement[];
    expect(radios.map((radio) => radio.value)).toEqual(['quick', 'standard', 'patient']);
    expect(radios.map((radio) => radio.checked)).toEqual([false, true, false]);
    expect(within(group).getByLabelText(en.windowPatient)).toBe(radios[2]);
    fireEvent.click(radios[2]!);
    expect(calls).toEqual(['window:patient']);
  });
});

describe('the welcome and the presence of the Socratic mark (VOX-D27)', () => {
  it('welcomes the learner before the start, with the method in three hints and the Socrates quotation', () => {
    const { ports } = fakePorts(viewFor('idle'));
    const { container } = render(<TalkScreen controller={ports} catalog={en} />);
    expect(screen.getByRole('heading', { level: 2 }).textContent).toBe(en.welcomeTitle);
    expect(container.querySelectorAll('.hints li').length).toBe(3);
    expect(container.querySelector('.quote')?.textContent).toContain(en.quote);
    expect(screen.getByTestId('start')).toBeTruthy();
  });
  it('shows the mark as the tutor’s presence in the live phases, tagged with the activity, and no welcome', () => {
    for (const phase of ['listening', 'thinking', 'speaking'] as const) {
      const { ports } = fakePorts(viewFor(phase));
      const { container, unmount } = render(<TalkScreen controller={ports} catalog={en} />);
      expect(container.querySelector('.hero')).toBeNull();
      expect(container.querySelector('.presence')?.getAttribute('data-activity')).toBe(phase);
      unmount();
    }
  });
});

describe('a calm screen for an adult', () => {
  it('has no photograph and no character: the only drawings are the microphone’s pictogram and the bust of Socrates, and both are hidden from assistive technology', () => {
    for (const phase of PHASES) {
      const { ports } = fakePorts(viewFor(phase));
      const { container, unmount } = render(<TalkScreen controller={ports} catalog={en} />);
      expect(container.querySelectorAll('img, picture, figure, canvas, video, audio, object, embed').length).toBe(0);
      expect(container.querySelector('.character, .picture-card')).toBeNull();
      expect(container.querySelectorAll('svg.socrates').length).toBeGreaterThanOrEqual(1);
      expect(container.querySelectorAll('svg:not(.socrates):not(.icon)').length).toBe(0);
      expect(container.querySelectorAll('svg text, svg title, svg tspan').length).toBe(0);
      for (const svg of container.querySelectorAll('svg')) expect(svg.getAttribute('aria-hidden')).toBe('true');
      unmount();
    }
  });
  it('has a name on every button that is its own text, in every phase', () => {
    for (const phase of PHASES) {
      const { ports } = fakePorts(viewFor(phase, phase === 'offline' ? { retry: { attempt: 10, gaveUp: true } } : {}));
      const { unmount } = render(<TalkScreen controller={ports} catalog={en} />);
      for (const control of screen.queryAllByRole('button')) {
        expect((control.textContent ?? '').trim()).toMatch(/\S/);
        expect(control.getAttribute('aria-label')).toBeNull(); // the visible text is the name
      }
      unmount();
    }
  });
  it('has one level-one heading and a main landmark, in every phase', () => {
    for (const phase of PHASES) {
      const { ports } = fakePorts(viewFor(phase));
      const { unmount } = render(<TalkScreen controller={ports} catalog={en} />);
      expect(screen.getAllByRole('heading', { level: 1 }).map((h) => h.textContent)).toEqual([en.appName]);
      expect(screen.getAllByRole('main').length).toBe(1);
      unmount();
    }
  });
  it('writes every word it shows from the catalog and from the transcript, and from nowhere else', () => {
    const marked = Object.fromEntries(MESSAGE_KEYS.map((key) => [key, `[[${key}]]`])) as unknown as Catalog;
    const spoken: TranscriptEntry[] = [{ speaker: 'tutor', id: 'e-1', text: '[[said]]', modality: null }, { speaker: 'learner', id: 'u-1', text: '[[typed words]]', modality: 'typed' }];
    for (const phase of PHASES) {
      const extra = { transcript: spoken, windowChoice: { current: 'standard' as const }, ...(phase === 'offline' ? { retry: { attempt: 10, gaveUp: true } } : {}) };
      const { ports } = fakePorts(viewFor(phase, extra));
      const { container, unmount } = render(<TalkScreen controller={ports} catalog={marked} />);
      const toggle = screen.queryByTestId('transcript-toggle');
      if (toggle !== null) fireEvent.click(toggle);
      const rest = (container.textContent ?? '').replace(/\[\[[^\]]+\]\]/g, '').trim();
      expect(rest, phase).toBe('');
      for (const element of container.querySelectorAll('[aria-label], [title], [placeholder], [alt]')) {
        for (const attribute of ['aria-label', 'title', 'placeholder', 'alt']) {
          const value = element.getAttribute(attribute);
          if (value !== null && value !== '') expect(value, `${phase} ${attribute}`).toMatch(/^\[\[[^\]]+\]\]$/);
        }
      }
      unmount();
    }
  });
});
