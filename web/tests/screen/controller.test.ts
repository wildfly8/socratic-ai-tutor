import { describe, expect, it } from 'vitest';
import type { MicrophoneResult } from '../../src/audio/microphone';
import type { AudioPorts } from '../../src/audio/webaudio';
import { GatewaySession, type SessionEvent } from '../../src/client/session';
import { TalkController, type WindowChoicePort, type WindowSetting } from '../../src/screen/controller';
import { MAX_TRANSCRIPT_ENTRIES } from '../../src/screen/transcript';
import { FakeEnv, type FakeSocket } from '../client/fakes';

const URL = 'wss://tutor.example.test/voice';
const TOKEN = 'synthetic-session-token-4711';

class FakeAudio implements AudioPorts {
  unlocked = 0;
  flushes = 0;
  enqueued: Int16Array[] = [];
  mics: Array<{ onFrame: (frame: Uint8Array<ArrayBuffer>) => void; onEnded: () => void; resolve: (result: MicrophoneResult) => void }> = [];
  micStops = 0;
  onDrained: () => void = () => undefined;
  unlock(): void { this.unlocked += 1; }
  openMic(onFrame: (frame: Uint8Array<ArrayBuffer>) => void, onEnded: () => void): Promise<MicrophoneResult> {
    return new Promise((resolve) => { this.mics.push({ onFrame, onEnded, resolve }); });
  }
  enqueue(samples: Int16Array): void { this.enqueued.push(samples); }
  flush(): void { this.flushes += 1; }
  setOnDrained(callback: () => void): void { this.onDrained = callback; }

  /** The browser grants the microphone that the screen asked for last. */
  async grant(): Promise<void> {
    this.mics[this.mics.length - 1]!.resolve({ ok: true, stop: () => { this.micStops += 1; } });
    await Promise.resolve();
    await Promise.resolve();
  }
  async refuse(error: 'denied' | 'unavailable' = 'denied'): Promise<void> {
    this.mics[this.mics.length - 1]!.resolve({ ok: false, error });
    await Promise.resolve();
    await Promise.resolve();
  }
  frame(bytes: Uint8Array<ArrayBuffer>): void { this.mics[this.mics.length - 1]!.onFrame(bytes); }
}

const loud = (): Uint8Array<ArrayBuffer> => { const out = new Uint8Array(640); const view = new DataView(out.buffer); for (let i = 0; i < 320; i++) view.setInt16(i * 2, i % 2 === 0 ? 3000 : -3000, true); return out; };
const quiet = (): Uint8Array<ArrayBuffer> => new Uint8Array(640);
const speechBytes = (samples: number): Uint8Array => { const out = new Uint8Array(samples * 2); const view = new DataView(out.buffer); for (let i = 0; i < samples; i++) view.setInt16(i * 2, 100 + i, true); return out; };

function make(options: { noSession?: boolean; windowChoice?: WindowChoicePort } = {}): { controller: TalkController; audio: FakeAudio; env: FakeEnv; clock: { now: number }; levels: number[]; socket: () => FakeSocket } {
  const audio = new FakeAudio();
  const env = new FakeEnv();
  const clock = { now: 1000 };
  const levels: number[] = [];
  const controller = new TalkController({
    audio,
    createSession: options.noSession ? () => null : (onEvent: (event: SessionEvent) => void) => new GatewaySession({ url: URL, token: TOKEN, env, onEvent }),
    now: () => clock.now,
    ...(options.windowChoice === undefined ? {} : { windowChoice: options.windowChoice }),
  });
  controller.subscribeLevel((level) => levels.push(level));
  return { controller, audio, env, clock, levels, socket: () => env.last };
}

async function goLive(rig: ReturnType<typeof make>): Promise<void> {
  rig.controller.start();
  rig.socket().open();
  rig.socket().say({ type: 'state', state: 'listening' });
  await rig.audio.grant();
}

describe('starting a lesson', () => {
  it('unlocks the audio and connects on the tap, and opens the microphone only when the gateway has answered', async () => {
    const rig = make();
    expect(rig.controller.getView().phase).toBe('idle');
    rig.controller.start();
    expect(rig.audio.unlocked).toBe(1);
    expect(rig.controller.getView().phase).toBe('connecting');
    expect(rig.audio.mics.length).toBe(0);
    rig.socket().open();
    expect(rig.socket().texts[0]).toMatchObject({ type: 'hello', session_token: TOKEN });
    expect(rig.audio.mics.length).toBe(0);
    rig.socket().say({ type: 'state', state: 'listening' });
    expect(rig.controller.getView()).toMatchObject({ phase: 'listening', micOpen: true });
    expect(rig.audio.mics.length).toBe(1);
    await rig.audio.grant();
  });
  it('gives up at once when the page has no gateway to connect to', () => {
    const rig = make({ noSession: true });
    rig.controller.start();
    expect(rig.controller.getView()).toMatchObject({ phase: 'offline', retry: { attempt: 0, gaveUp: true } });
  });
});

describe('the learner’s voice going to the gateway', () => {
  it('sends the microphone’s frames, as they are, while the lesson is live', async () => {
    const rig = make();
    await goLive(rig);
    rig.audio.frame(loud());
    rig.audio.frame(quiet());
    expect(rig.socket().binaries.length).toBe(2);
    expect(rig.socket().binaries[0]!.length).toBe(640);
    expect(new DataView(rig.socket().binaries[0]!.buffer).getInt16(0, true)).toBe(3000);
  });
  it('shows the level of what it hears', async () => {
    const rig = make();
    await goLive(rig);
    rig.clock.now += 100;
    rig.audio.frame(loud());
    expect(rig.levels.length).toBeGreaterThan(0);
    expect(Math.max(...rig.levels)).toBeGreaterThan(0.3);
    expect(Math.max(...rig.levels)).toBeLessThanOrEqual(1);
  });
  it('sends nothing after the microphone has been closed, and closes it when the lesson leaves the live phases', async () => {
    const rig = make();
    await goLive(rig);
    rig.socket().say({ type: 'closed', reason: 'fenced' });
    expect(rig.audio.micStops).toBe(1);
    const sent = rig.socket().binaries.length;
    rig.audio.frame(loud()); // a frame that was already on its way
    expect(rig.socket().binaries.length).toBe(sent);
  });
});

describe('the tutor’s voice coming from the gateway', () => {
  it('plays the audio of a stream, joining frames that end in the middle of a sample', async () => {
    const rig = make();
    await goLive(rig);
    rig.socket().say({ type: 'state', state: 'speaking' });
    const bytes = speechBytes(6); // 12 bytes
    rig.socket().sayAudio(bytes.subarray(0, 5));
    rig.socket().sayAudio(bytes.subarray(5, 6));
    rig.socket().sayAudio(bytes.subarray(6, 12));
    expect(rig.audio.enqueued.flatMap((chunk) => [...chunk])).toEqual([100, 101, 102, 103, 104, 105]);
    expect(rig.controller.getView().phase).toBe('speaking');
  });
  it('drops audio that arrives when the tutor is not speaking', async () => {
    const rig = make();
    await goLive(rig);
    rig.socket().sayAudio(speechBytes(10));
    expect(rig.audio.enqueued).toEqual([]);
  });
  it('forgets half a sample left over from one stream when the next one begins', async () => {
    const rig = make();
    await goLive(rig);
    rig.socket().say({ type: 'state', state: 'speaking' });
    rig.socket().sayAudio(Uint8Array.of(1, 0, 7)); // one sample and half of another
    rig.socket().say({ type: 'state', state: 'listening' });
    rig.socket().say({ type: 'state', state: 'speaking' });
    rig.socket().sayAudio(Uint8Array.of(2, 0));
    expect(rig.audio.enqueued.flatMap((chunk) => [...chunk])).toEqual([1, 2]);
  });
  it('ends a sentence that the gateway has finished sending only when the client has finished playing it, and sends silence meanwhile', async () => {
    const rig = make();
    await goLive(rig);
    rig.socket().say({ type: 'state', state: 'speaking' });
    rig.socket().sayAudio(speechBytes(320));
    rig.audio.frame(loud()); // the gateway still says speaking: the frame goes as it is, so that it can hear a barge-in
    rig.socket().say({ type: 'state', state: 'listening' });
    expect(rig.controller.getView().phase).toBe('speaking'); // the tail is still playing
    expect(rig.audio.flushes).toBe(0);
    rig.audio.frame(loud()); // the client's own voice is what the microphone hears now: silence goes in its place
    const tailFrames = rig.socket().binaries.slice(-1);
    expect(tailFrames.length).toBe(1);
    expect(tailFrames.every((frame) => frame.length === 640 && frame.every((byte) => byte === 0))).toBe(true);
    rig.audio.onDrained();
    expect(rig.controller.getView().phase).toBe('listening');
    rig.audio.frame(loud());
    expect(new DataView(rig.socket().binaries.slice(-1)[0]!.buffer).getInt16(0, true)).toBe(3000);
  });
  it('sends the first frame of a learner who speaks over the tail unmuted, and stops the tail', async () => {
    const rig = make();
    await goLive(rig);
    rig.socket().say({ type: 'state', state: 'speaking' });
    rig.socket().sayAudio(speechBytes(320));
    rig.socket().say({ type: 'state', state: 'listening' });
    for (let i = 0; i < 6; i++) { rig.clock.now += 20; rig.audio.frame(loud()); }
    expect(rig.audio.flushes).toBe(1);
    expect(rig.controller.getView().phase).toBe('listening');
    expect(new DataView(rig.socket().binaries.slice(-1)[0]!.buffer).getInt16(0, true)).toBe(3000);
  });
});

describe('barge-in', () => {
  it('stops the tutor at once when the gateway, having heard the learner, says listening', async () => {
    const rig = make();
    await goLive(rig);
    rig.socket().say({ type: 'state', state: 'speaking' });
    rig.socket().sayAudio(speechBytes(8000));
    for (let i = 0; i < 10; i++) { rig.clock.now += 20; rig.audio.frame(loud()); }
    expect(rig.audio.flushes).toBe(0); // heard, but the gateway decides
    expect(rig.controller.getView().phase).toBe('speaking');
    rig.socket().say({ type: 'state', state: 'listening' });
    expect(rig.audio.flushes).toBe(1);
    expect(rig.controller.getView().phase).toBe('listening');
  });
  it('does not cut a sentence short when the learner made no sound', async () => {
    const rig = make();
    await goLive(rig);
    rig.socket().say({ type: 'state', state: 'speaking' });
    rig.socket().sayAudio(speechBytes(8000));
    for (let i = 0; i < 10; i++) { rig.clock.now += 20; rig.audio.frame(quiet()); }
    rig.socket().say({ type: 'state', state: 'listening' });
    expect(rig.audio.flushes).toBe(0);
    expect(rig.controller.getView().phase).toBe('speaking');
  });
});

describe('hold to talk', () => {
  it('tells the gateway down and up, and stops the tutor at once on a press', async () => {
    const rig = make();
    await goLive(rig);
    rig.socket().say({ type: 'state', state: 'speaking' });
    rig.socket().sayAudio(speechBytes(8000));
    rig.controller.talkDown();
    expect(rig.audio.flushes).toBe(1);
    expect(rig.controller.getView()).toMatchObject({ phase: 'listening', talkHeld: true });
    rig.socket().sayAudio(speechBytes(100)); // audio already on its way is dropped
    expect(rig.audio.enqueued.length).toBe(1);
    rig.controller.talkUp();
    expect(rig.socket().texts.slice(1)).toEqual([{ type: 'talk_button', state: 'down' }, { type: 'talk_button', state: 'up' }]);
    expect(rig.controller.getView().talkHeld).toBe(false);
  });
  it('does nothing before the lesson is live', () => {
    const rig = make();
    rig.controller.talkDown();
    rig.controller.talkUp();
    expect(rig.env.sockets).toEqual([]);
  });
});

describe('the connection', () => {
  it('goes offline when it is lost, closes the microphone, and is live again with a new connection after the backoff', async () => {
    const rig = make();
    rig.env.randoms = [0];
    await goLive(rig);
    rig.socket().drop();
    expect(rig.controller.getView()).toMatchObject({ phase: 'offline', micOpen: false, retry: { attempt: 1, gaveUp: false } });
    expect(rig.audio.micStops).toBe(1);
    rig.env.advance(300);
    rig.socket().open();
    expect(rig.socket().texts[0]).toMatchObject({ connection_id: 'conn-2' });
    rig.socket().say({ type: 'state', state: 'listening' });
    expect(rig.controller.getView()).toMatchObject({ phase: 'listening', micOpen: true });
    expect(rig.audio.mics.length).toBe(2);
    await rig.audio.grant();
  });
  it('stays fenced, showing it, and never reconnects', async () => {
    const rig = make();
    await goLive(rig);
    rig.socket().say({ type: 'closed', reason: 'fenced' });
    expect(rig.controller.getView()).toMatchObject({ phase: 'fenced', micOpen: false });
    rig.env.advance(10 * 60_000);
    rig.controller.start();
    rig.controller.retry();
    expect(rig.env.sockets.length).toBe(1);
    expect(rig.controller.getView().phase).toBe('fenced');
  });
  it('gives up after the budget, and tries again on the tap', async () => {
    const rig = make();
    rig.controller.start();
    for (let i = 0; i < 11; i++) { rig.socket().drop(); rig.env.advance(11_000); }
    expect(rig.controller.getView()).toMatchObject({ phase: 'offline', retry: { gaveUp: true } });
    const sockets = rig.env.sockets.length;
    rig.controller.retry();
    expect(rig.env.sockets.length).toBe(sockets + 1);
    expect(rig.controller.getView().phase).toBe('connecting');
  });
});

describe('the microphone', () => {
  it('blocks the microphone, and keeps the connection, when it is refused', async () => {
    const rig = make();
    rig.controller.start();
    rig.socket().open();
    rig.socket().say({ type: 'state', state: 'listening' });
    await rig.audio.refuse('denied');
    expect(rig.controller.getView()).toMatchObject({ phase: 'blocked', micOpen: false, talkEnabled: false, typedEnabled: true, stopEnabled: true });
    expect(rig.socket().closedWith).toBeNull(); // the session is up: the lesson goes on by typing
    rig.env.advance(60_000);
    expect(rig.env.sockets.length).toBe(1);
  });
  it('lets the learner type, and hears the tutor, while the microphone is blocked', async () => {
    const rig = make();
    rig.controller.start();
    rig.socket().open();
    rig.socket().say({ type: 'state', state: 'listening' });
    await rig.audio.refuse('denied');
    expect(rig.controller.submitText('I would say the premise is false.', false)).toBe('sent');
    expect(rig.socket().texts.slice(1)).toEqual([{ type: 'text', text: 'I would say the premise is false.', pasted: false }]);
    rig.socket().say({ type: 'state', state: 'thinking' });
    rig.socket().say({ type: 'state', state: 'speaking' });
    rig.socket().sayAudio(speechBytes(40));
    expect(rig.audio.enqueued.length).toBe(1);
    expect(rig.controller.getView()).toMatchObject({ phase: 'blocked', activity: 'speaking' });
  });
  it('blocks the microphone when there is none to open, and when it goes away', async () => {
    const rig = make();
    rig.controller.start();
    rig.socket().open();
    rig.socket().say({ type: 'state', state: 'listening' });
    await rig.audio.refuse('unavailable');
    expect(rig.controller.getView().phase).toBe('blocked');
    const again = make();
    await goLive(again);
    again.audio.mics[0]!.onEnded();
    expect(again.controller.getView().phase).toBe('blocked');
    expect(again.socket().closedWith).toBeNull();
  });
  it('lets go of a held talk button at the gateway when the microphone goes away', async () => {
    const rig = make();
    await goLive(rig);
    rig.controller.talkDown();
    rig.audio.mics[0]!.onEnded();
    expect(rig.socket().texts.slice(1)).toEqual([{ type: 'talk_button', state: 'down' }, { type: 'talk_button', state: 'up' }]);
  });
  it('closes a microphone that was granted after the lesson had already left the live phases', async () => {
    const rig = make();
    rig.controller.start();
    rig.socket().open();
    rig.socket().say({ type: 'state', state: 'listening' });
    rig.controller.pause(); // the page went to the background while the browser was asking
    await rig.audio.grant();
    expect(rig.audio.micStops).toBe(1);
    expect(rig.controller.getView().phase).toBe('idle');
  });
  it('asks for the microphone again on the learner’s tap, over the connection that is up', async () => {
    const rig = make();
    rig.controller.start();
    rig.socket().open();
    rig.socket().say({ type: 'state', state: 'listening' });
    await rig.audio.refuse();
    rig.controller.retry();
    expect(rig.controller.getView()).toMatchObject({ phase: 'listening', micOpen: true });
    expect(rig.env.sockets.length).toBe(1); // no new session
    expect(rig.audio.mics.length).toBe(2);
    await rig.audio.grant();
    rig.audio.frame(loud());
    expect(rig.socket().binaries.length).toBe(1);
  });
});

describe('typed messages and Stop', () => {
  it('sends a typed message as it was typed, and says that it went', async () => {
    const rig = make();
    await goLive(rig);
    expect(rig.controller.submitText('  both premises hold  \n', true)).toBe('sent');
    expect(rig.socket().texts.slice(1)).toEqual([{ type: 'text', text: '  both premises hold  \n', pasted: true }]);
  });
  it('stops the tutor’s audio at once, before the message goes, as a barge-in does', async () => {
    const rig = make();
    await goLive(rig);
    rig.socket().say({ type: 'state', state: 'speaking' });
    rig.socket().sayAudio(speechBytes(8000));
    expect(rig.controller.submitText('Wait.', false)).toBe('sent');
    expect(rig.audio.flushes).toBe(1);
    expect(rig.controller.getView().phase).toBe('listening');
    rig.socket().sayAudio(speechBytes(100)); // what was already on its way is dropped
    expect(rig.audio.enqueued.length).toBe(1);
    rig.socket().say({ type: 'state', state: 'thinking' });
    expect(rig.controller.getView().phase).toBe('thinking');
  });
  it('refuses what the gateway would refuse, sends nothing, and leaves the tutor speaking', async () => {
    const rig = make();
    await goLive(rig);
    rig.socket().say({ type: 'state', state: 'speaking' });
    rig.socket().sayAudio(speechBytes(8000));
    expect(rig.controller.submitText('   ', false)).toBe('blank_text');
    expect(rig.controller.submitText('x'.repeat(2001), false)).toBe('text_too_long');
    expect(rig.controller.submitText('a\ud800', false)).toBe('invalid_text');
    expect(rig.socket().texts.length).toBe(1); // hello only
    expect(rig.audio.flushes).toBe(0);
    expect(rig.controller.getView().phase).toBe('speaking');
  });
  it('says that nothing went when the connection is not up, and does not keep the message', () => {
    const rig = make();
    expect(rig.controller.submitText('Hello.', false)).toBe('not_connected'); // not started
    rig.controller.start();
    expect(rig.controller.submitText('Hello.', false)).toBe('not_connected'); // connecting
    rig.socket().open();
    rig.socket().say({ type: 'state', state: 'listening' });
    rig.socket().drop();
    expect(rig.controller.submitText('Hello.', false)).toBe('not_connected'); // offline
    rig.env.advance(11_000);
    rig.socket().open();
    expect(rig.socket().texts).toEqual([{ type: 'hello', session_token: TOKEN, connection_id: 'conn-2' }]);
  });
  it('says that the message failed when the connection broke between the screen’s state and the socket', async () => {
    const rig = make();
    await goLive(rig);
    rig.socket().send = () => { throw new Error('closing'); };
    expect(rig.controller.submitText('Hello.', false)).toBe('failed');
  });
  it('sends Stop once, stops the tutor, and shows that the lesson is ending until it answers', async () => {
    const rig = make();
    await goLive(rig);
    rig.socket().say({ type: 'state', state: 'speaking' });
    rig.socket().sayAudio(speechBytes(8000));
    rig.controller.stop();
    rig.controller.stop();
    expect(rig.socket().texts.slice(1)).toEqual([{ type: 'stop' }]);
    expect(rig.audio.flushes).toBe(1);
    expect(rig.controller.getView()).toMatchObject({ stopping: true, stopEnabled: false });
    rig.socket().say({ type: 'state', state: 'thinking' });
    expect(rig.controller.getView().stopping).toBe(true);
    rig.socket().say({ type: 'state', state: 'listening' });
    expect(rig.controller.getView()).toMatchObject({ stopping: false, stopEnabled: true });
  });
  it('ends the lesson when the gateway closes the connection with reason ended', async () => {
    const rig = make();
    await goLive(rig);
    rig.controller.stop();
    rig.socket().say({ type: 'closed', reason: 'ended' });
    expect(rig.controller.getView()).toMatchObject({ phase: 'ended', typedEnabled: false, stopEnabled: false, micOpen: false });
    expect(rig.controller.submitText('Wait.', false)).toBe('not_connected');
  });
});

describe('the transcript', () => {
  const tutor = (id: string, text: string) => ({ type: 'caption', speaker: 'tutor', id, text });
  const learner = (id: string, text: string, modality: 'voice' | 'typed') => ({ type: 'caption', speaker: 'learner', id, text, modality });

  it('is empty before anything is said, and grows with what the gateway captions, in order', async () => {
    const rig = make();
    expect(rig.controller.getView().transcript).toEqual([]);
    await goLive(rig);
    rig.socket().say(tutor('e-1', 'What would count as a counterexample?'));
    rig.socket().say(learner('u-1', 'A case where both premises hold.', 'voice'));
    rig.socket().say(learner('u-2', 'And the conclusion fails.', 'typed'));
    expect(rig.controller.getView().transcript).toEqual([
      { speaker: 'tutor', id: 'e-1', text: 'What would count as a counterexample?', modality: null },
      { speaker: 'learner', id: 'u-1', text: 'A case where both premises hold.', modality: 'voice' },
      { speaker: 'learner', id: 'u-2', text: 'And the conclusion fails.', modality: 'typed' },
    ]);
  });
  it('keeps a caption that arrives twice once, and tells the screen only when something was added', async () => {
    const rig = make();
    await goLive(rig);
    let notified = 0;
    rig.controller.subscribe(() => { notified += 1; });
    rig.socket().say(tutor('e-1', 'Why?'));
    const afterFirst = notified;
    expect(afterFirst).toBe(1);
    rig.socket().say(tutor('e-1', 'Why?'));
    expect(notified).toBe(afterFirst);
    expect(rig.controller.getView().transcript.length).toBe(1);
  });
  it('keeps only the most recent entries', async () => {
    const rig = make();
    await goLive(rig);
    for (let i = 0; i < MAX_TRANSCRIPT_ENTRIES + 25; i++) rig.socket().say(tutor(`e-${i}`, `Line ${i}.`));
    const entries = rig.controller.getView().transcript;
    expect(entries.length).toBe(MAX_TRANSCRIPT_ENTRIES);
    expect(entries[0]?.id).toBe('e-25');
    expect(entries[entries.length - 1]?.id).toBe(`e-${MAX_TRANSCRIPT_ENTRIES + 24}`);
  });
  it('stays through a dropped connection, a pause and the end of the lesson: it is the page’s memory, for the page’s life', async () => {
    const rig = make();
    await goLive(rig);
    rig.socket().say(tutor('e-1', 'Why?'));
    rig.socket().drop();
    expect(rig.controller.getView().transcript.length).toBe(1);
    rig.controller.pause();
    expect(rig.controller.getView().transcript.length).toBe(1);
    rig.controller.start();
    rig.socket().open();
    rig.socket().say({ type: 'state', state: 'listening' });
    rig.socket().say({ type: 'closed', reason: 'ended' });
    expect(rig.controller.getView()).toMatchObject({ phase: 'ended' });
    expect(rig.controller.getView().transcript.length).toBe(1);
  });
  it('is not written anywhere but the view: not in the controller’s own serialization', async () => {
    const rig = make();
    await goLive(rig);
    rig.socket().say(tutor('e-1', 'synthetic-private-words-4711'));
    expect(JSON.stringify(rig.controller)).not.toContain('synthetic-private-words');
  });
  it('ignores a caption that arrives before the gateway has answered', () => {
    const rig = make();
    rig.controller.start();
    rig.socket().open();
    rig.socket().say(tutor('e-0', 'Too early.'));
    expect(rig.controller.getView().transcript).toEqual([]);
  });
});

describe('the silence window the learner may choose', () => {
  function port(current: WindowSetting): WindowChoicePort & { chosen: WindowSetting[] } {
    const chosen: WindowSetting[] = [];
    return { current, choose: (setting) => void chosen.push(setting), chosen };
  }
  it('offers no choice when nobody holds it', () => {
    expect(make().controller.getView().windowChoice).toBeNull();
    make().controller.chooseWindow('patient'); // nothing to tell: nothing happens
  });
  it('shows the current setting and tells whoever holds the choice what the learner picked, once per change', () => {
    const holder = port('standard');
    const rig = make({ windowChoice: holder });
    expect(rig.controller.getView().windowChoice).toEqual({ current: 'standard' });
    let notified = 0;
    rig.controller.subscribe(() => { notified += 1; });
    rig.controller.chooseWindow('patient');
    rig.controller.chooseWindow('patient');
    expect(holder.chosen).toEqual(['patient']);
    expect(rig.controller.getView().windowChoice).toEqual({ current: 'patient' });
    expect(notified).toBe(1);
    rig.controller.chooseWindow('quick');
    expect(holder.chosen).toEqual(['patient', 'quick']);
  });
  it('refuses a setting that is not one of the three', () => {
    const holder = port('standard');
    const rig = make({ windowChoice: holder });
    rig.controller.chooseWindow('instant' as WindowSetting);
    expect(holder.chosen).toEqual([]);
    expect(rig.controller.getView().windowChoice).toEqual({ current: 'standard' });
  });
});

describe('the page going to the background', () => {
  it('stops everything and waits for a tap', async () => {
    const rig = make();
    await goLive(rig);
    rig.socket().say({ type: 'state', state: 'speaking' });
    rig.socket().sayAudio(speechBytes(800));
    rig.controller.pause();
    expect(rig.controller.getView()).toMatchObject({ phase: 'idle', micOpen: false });
    expect(rig.audio.flushes).toBe(1);
    expect(rig.audio.micStops).toBe(1);
    expect(rig.socket().closedWith).toBe(1000);
    rig.controller.start();
    expect(rig.env.sockets.length).toBe(2);
  });
});

describe('what the screen reads', () => {
  it('notifies when the view changes and not when only the voice level does', async () => {
    const rig = make();
    let notified = 0;
    const stop = rig.controller.subscribe(() => { notified += 1; });
    await goLive(rig);
    const afterStart = notified;
    expect(afterStart).toBeGreaterThan(0);
    for (let i = 0; i < 20; i++) { rig.clock.now += 20; rig.audio.frame(loud()); }
    expect(notified).toBe(afterStart);
    rig.socket().say({ type: 'state', state: 'thinking' });
    expect(notified).toBeGreaterThan(afterStart);
    stop();
    const frozen = notified;
    rig.socket().say({ type: 'state', state: 'listening' });
    expect(notified).toBe(frozen);
  });
  it('gives the same view object while nothing in it changes', async () => {
    const rig = make();
    await goLive(rig);
    const view = rig.controller.getView();
    rig.clock.now += 50;
    rig.audio.frame(loud());
    rig.audio.frame(loud());
    expect(rig.controller.getView()).toBe(view);
  });
  it('never shows the credential', async () => {
    const rig = make();
    await goLive(rig);
    expect(JSON.stringify(rig.controller.getView())).not.toContain(TOKEN);
    expect(JSON.stringify(rig.controller)).not.toContain(TOKEN);
  });
});
