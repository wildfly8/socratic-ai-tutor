import fc from 'fast-check';
import { describe, expect, it } from 'vitest';
import type { SessionStatus } from '../../src/client/session';
import {
  BARGE_IN_WINDOW_MS,
  INITIAL,
  PHASES,
  captureMuted,
  micOpen,
  phaseOf,
  reduce,
  talkEnabled,
  type Effect,
  type ScreenEvent,
  type ScreenState,
} from '../../src/screen/state';

type Step = readonly [ScreenState, readonly Effect[]];

/** Runs events from a state and returns the final state and every effect, in order. */
function run(events: readonly ScreenEvent[], from: ScreenState = INITIAL): { state: ScreenState; effects: Effect[]; each: Step[] } {
  let state = from;
  const effects: Effect[] = [];
  const each: Step[] = [];
  for (const event of events) {
    const step = reduce(state, event);
    state = step[0];
    effects.push(...step[1]);
    each.push(step);
  }
  return { state, effects, each };
}

const kinds = (effects: readonly Effect[]): string[] => effects.map((e) => (e.kind === 'send-talk' ? `send-talk:${e.down}` : e.kind));
const session = (status: SessionStatus): ScreenEvent => ({ type: 'session', status });
const gateway = (state: 'listening' | 'thinking' | 'speaking', at = 0): ScreenEvent => ({ type: 'gateway-state', state, at });
const LIVE: readonly ScreenEvent[] = [{ type: 'tap-start' }, session({ name: 'open' }), gateway('listening')];

function live(...more: ScreenEvent[]): ScreenState {
  return run([...LIVE, ...more]).state;
}
const speakingWithAudio = (): ScreenState => live(gateway('speaking'), { type: 'audio-chunk' });

describe('starting', () => {
  it('begins idle with nothing open: no microphone, no talk button, no picture', () => {
    expect(phaseOf(INITIAL)).toBe('idle');
    expect(micOpen(INITIAL)).toBe(false);
    expect(talkEnabled(INITIAL)).toBe(false);
    expect(INITIAL.picture).toBeNull();
  });
  it('connects on the child’s tap, unlocking the audio inside the gesture first', () => {
    const { state, effects } = run([{ type: 'tap-start' }]);
    expect(phaseOf(state)).toBe('connecting');
    expect(kinds(effects)).toEqual(['unlock-audio', 'start-session']);
    expect(micOpen(state)).toBe(false); // the microphone is not opened before the gateway has answered
  });
  it('opens the microphone at the gateway’s first state and not before', () => {
    const first = run([{ type: 'tap-start' }, session({ name: 'connecting' }), session({ name: 'open' })]);
    expect(micOpen(first.state)).toBe(false);
    const second = run([gateway('listening')], first.state);
    expect(phaseOf(second.state)).toBe('listening');
    expect(kinds(second.effects)).toEqual(['open-mic']);
    expect(micOpen(second.state)).toBe(true);
  });
  it('ignores a second tap', () => {
    const connecting = run([{ type: 'tap-start' }]).state;
    expect(run([{ type: 'tap-start' }], connecting)).toMatchObject({ state: connecting, effects: [] });
  });
  it('ignores what the gateway says before the child has started', () => {
    expect(run([gateway('speaking'), { type: 'audio-chunk' }, { type: 'display', asset: 'x' }]).state).toEqual(INITIAL);
  });
});

describe('the tutor’s turns', () => {
  it('follows the gateway through listening, thinking and speaking', () => {
    const phases = [gateway('thinking'), gateway('speaking'), gateway('listening')].map((_event, i, all) => phaseOf(live(...all.slice(0, i + 1))));
    expect(phases).toEqual(['thinking', 'speaking', 'listening']);
  });
  it('plays the tutor’s audio only while the gateway says the tutor is speaking, and drops the rest', () => {
    const speaking = run([{ type: 'audio-chunk' }], live(gateway('speaking')));
    expect(kinds(speaking.effects)).toEqual(['play-chunk']);
    expect(speaking.state.playing).toBe(true);
    for (const quiet of [live(), live(gateway('thinking'))]) {
      const dropped = run([{ type: 'audio-chunk' }], quiet);
      expect(kinds(dropped.effects)).toEqual(['drop-chunk']);
      expect(dropped.state.playing).toBe(false);
    }
  });
  it('is speaking as soon as the gateway says so, before the first audio arrives', () => {
    expect(phaseOf(live(gateway('speaking')))).toBe('speaking');
  });
  it('stays speaking while audio plays after the gateway has finished sending it (the natural end), and mutes the microphone then', () => {
    const tail = run([gateway('listening', 5000)], speakingWithAudio());
    expect(phaseOf(tail.state)).toBe('speaking');
    expect(tail.effects).toEqual([]); // nothing is cut off
    expect(captureMuted(tail.state)).toBe(true); // what the tablet's own speaker is saying must not reach recognition (VOX-I1)
    const done = run([{ type: 'playback-drained' }], tail.state);
    expect(phaseOf(done.state)).toBe('listening');
    expect(captureMuted(done.state)).toBe(false);
    expect(done.effects).toEqual([]);
  });
  it('does not mute the microphone while the gateway itself says the tutor is speaking: that is how the gateway hears a barge-in', () => {
    expect(captureMuted(speakingWithAudio())).toBe(false);
  });
  it('carries on speaking through a gap in the audio while the gateway is still speaking', () => {
    const gap = run([{ type: 'playback-drained' }], speakingWithAudio());
    expect(phaseOf(gap.state)).toBe('speaking');
    expect(run([{ type: 'audio-chunk' }], gap.state).effects).toEqual([{ kind: 'play-chunk' }]);
  });
  it('moves to thinking at the end of the tail too', () => {
    const tail = run([gateway('thinking', 5000)], speakingWithAudio());
    expect(phaseOf(tail.state)).toBe('speaking');
    expect(phaseOf(run([{ type: 'playback-drained' }], tail.state).state)).toBe('thinking');
  });
});

describe('barge-in: the child speaks while the tutor is talking', () => {
  it('stops the audio at once when the gateway, having heard the child, says listening', () => {
    const heard = run([{ type: 'child-voice', at: 4000 }, { type: 'child-voice', at: 4300 }], speakingWithAudio());
    expect(heard.effects).toEqual([]); // the gateway decides; the voice is only remembered
    const stopped = run([gateway('listening', 4500)], heard.state);
    expect(kinds(stopped.effects)).toEqual(['flush-playback']);
    expect(phaseOf(stopped.state)).toBe('listening');
    expect(stopped.state.playing).toBe(false);
  });
  it('lets the sentence finish when the child was heard a while ago and the gateway simply finished', () => {
    const old = run([{ type: 'child-voice', at: 1000 }], speakingWithAudio()).state;
    const natural = run([gateway('listening', 1000 + BARGE_IN_WINDOW_MS + 1)], old);
    expect(natural.effects).toEqual([]);
    expect(phaseOf(natural.state)).toBe('speaking');
    const justInTime = run([gateway('listening', 1000 + BARGE_IN_WINDOW_MS)], old);
    expect(kinds(justInTime.effects)).toEqual(['flush-playback']);
  });
  it('counts only the voice heard since the tutor began the sentence: a child who spoke just before it is not interrupting it', () => {
    const before = run([{ type: 'child-voice', at: 900 }, gateway('speaking', 1000), { type: 'audio-chunk' }], live()).state;
    expect(before.lastVoiceAt).toBeNull();
    const natural = run([gateway('listening', 1100)], before); // the gateway sent it all at once; nobody spoke over it
    expect(natural.effects).toEqual([]);
    expect(phaseOf(natural.state)).toBe('speaking');
  });
  it('keeps the voice heard while the tutor was already speaking when its next message follows without a pause', () => {
    const heard = run([gateway('speaking', 1000), { type: 'audio-chunk' }, { type: 'child-voice', at: 1200 }, gateway('speaking', 1300)], live()).state;
    expect(heard.lastVoiceAt).toBe(1200);
  });
  it('stops the tail on the spot when the child speaks over it', () => {
    const tail = run([gateway('listening', 5000)], speakingWithAudio()).state;
    const over = run([{ type: 'child-voice', at: 5200 }], tail);
    expect(kinds(over.effects)).toEqual(['flush-playback']);
    expect(phaseOf(over.state)).toBe('listening');
    expect(captureMuted(over.state)).toBe(false);
  });
  it('does not stop the tutor on a local detection alone while the gateway says the tutor is speaking', () => {
    const detected = run([{ type: 'child-voice', at: 100 }], speakingWithAudio());
    expect(detected.effects).toEqual([]);
    expect(detected.state.playing).toBe(true);
    expect(phaseOf(detected.state)).toBe('speaking');
  });
  it('is immediate and explicit with the tap-to-talk button: the audio stops, the gateway is told, the screen listens', () => {
    const pressed = run([{ type: 'talk-down' }], speakingWithAudio());
    expect(kinds(pressed.effects)).toEqual(['flush-playback', 'send-talk:true']);
    expect(phaseOf(pressed.state)).toBe('listening');
    expect(pressed.state.talkHeld).toBe(true);
    expect(pressed.state.playing).toBe(false);
  });
  it('drops the audio that was already on its way when the child pressed, until the gateway has spoken again', () => {
    const pressed = run([{ type: 'talk-down' }], speakingWithAudio()).state;
    const late = run([{ type: 'audio-chunk' }, { type: 'audio-chunk' }], pressed);
    expect(kinds(late.effects)).toEqual(['drop-chunk', 'drop-chunk']);
    expect(phaseOf(late.state)).toBe('listening');
    const confirmed = run([gateway('listening', 100)], late.state);
    expect(confirmed.state.interrupted).toBe(false);
    expect(run([gateway('speaking', 200), { type: 'audio-chunk' }], confirmed.state).effects).toEqual([{ kind: 'play-chunk' }]);
  });
  it('treats a press while the gateway is speaking but nothing is queued as an interruption too', () => {
    const pressed = run([{ type: 'talk-down' }], live(gateway('speaking')));
    expect(kinds(pressed.effects)).toEqual(['send-talk:true']);
    expect(kinds(run([{ type: 'audio-chunk' }], pressed.state).effects)).toEqual(['drop-chunk']);
    expect(phaseOf(pressed.state)).toBe('listening');
  });
  it('also cuts the tail when the child presses the button', () => {
    const tail = run([gateway('listening', 5000)], speakingWithAudio()).state;
    const pressed = run([{ type: 'talk-down' }], tail);
    expect(kinds(pressed.effects)).toEqual(['flush-playback', 'send-talk:true']);
    expect(pressed.state.interrupted).toBe(false); // the gateway was not speaking: nothing of it is on the way
  });
  it('holds a barge-in by the button against the gateway’s later confirmation', () => {
    const state = run([{ type: 'talk-down' }, gateway('listening', 10), { type: 'talk-up' }], speakingWithAudio());
    expect(kinds(state.effects)).toEqual(['flush-playback', 'send-talk:true', 'send-talk:false']);
    expect(phaseOf(state.state)).toBe('listening');
  });
});

describe('tap to talk', () => {
  it('says down and up, once each, in the states where the child can be heard', () => {
    for (const events of [[], [gateway('thinking')], [gateway('speaking')]]) {
      const base = live(...events);
      const pressed = run([{ type: 'talk-down' }, { type: 'talk-down' }, { type: 'talk-up' }, { type: 'talk-up' }], base);
      expect(kinds(pressed.effects.filter((e) => e.kind === 'send-talk'))).toEqual(['send-talk:true', 'send-talk:false']);
      expect(pressed.state.talkHeld).toBe(false);
    }
  });
  it('is not available before the lesson is live, while offline, or after it is over', () => {
    for (const state of [INITIAL, run([{ type: 'tap-start' }]).state, run([session({ name: 'waiting', attempt: 1, delayMs: 5 })], live()).state]) {
      expect(talkEnabled(state)).toBe(false);
      expect(run([{ type: 'talk-down' }, { type: 'talk-up' }], state).effects).toEqual([]);
    }
  });
  it('is released when the connection is lost, without a message that could not be sent', () => {
    const held = run([{ type: 'talk-down' }], live()).state;
    const lost = run([session({ name: 'waiting', attempt: 1, delayMs: 5 })], held);
    expect(lost.state.talkHeld).toBe(false);
    expect(kinds(lost.effects)).toEqual(['close-mic']);
    expect(run([{ type: 'talk-up' }], lost.state).effects).toEqual([]);
  });
});

describe('losing and finding the connection again', () => {
  it('goes offline when the session waits to retry, closing the microphone and the audio and forgetting the lesson’s screen', () => {
    const state = run([{ type: 'display', asset: 'apple-1' }, { type: 'talk-down' }], speakingWithAudio()).state;
    const lost = run([session({ name: 'waiting', attempt: 2, delayMs: 800 })], state);
    expect(phaseOf(lost.state)).toBe('offline');
    expect(lost.state.retry).toEqual({ attempt: 2, gaveUp: false });
    expect(kinds(lost.effects).sort()).toEqual(['close-mic']); // the audio was already flushed by the press
    expect(lost.state).toMatchObject({ picture: null, talkHeld: false, playing: false, gateway: null, interrupted: false });
    expect(micOpen(lost.state)).toBe(false);
  });
  it('flushes the tutor’s audio when it goes offline with some playing', () => {
    const lost = run([session({ name: 'waiting', attempt: 1, delayMs: 800 })], speakingWithAudio());
    expect(kinds(lost.effects).sort()).toEqual(['close-mic', 'flush-playback']);
  });
  it('is offline from connecting too, without a microphone to close', () => {
    const lost = run([session({ name: 'waiting', attempt: 1, delayMs: 800 })], run([{ type: 'tap-start' }]).state);
    expect(phaseOf(lost.state)).toBe('offline');
    expect(lost.effects).toEqual([]);
  });
  it('is live again, with the microphone reopened, at the next first state', () => {
    const lost = run([session({ name: 'waiting', attempt: 1, delayMs: 800 })], live()).state;
    const back = run([session({ name: 'connecting' }), session({ name: 'open' }), gateway('listening', 9)], lost);
    expect(phaseOf(back.state)).toBe('listening');
    expect(back.state.retry).toBeNull();
    expect(kinds(back.effects)).toEqual(['open-mic']);
  });
  it('gives up when the session does, and starts a new session only when the grown-up taps to try again', () => {
    const gaveUp = run([session({ name: 'waiting', attempt: 3, delayMs: 800 }), session({ name: 'gave_up' })], live());
    expect(phaseOf(gaveUp.state)).toBe('offline');
    expect(gaveUp.state.retry).toEqual({ attempt: 3, gaveUp: true });
    const retry = run([{ type: 'tap-retry' }], gaveUp.state);
    expect(phaseOf(retry.state)).toBe('connecting');
    expect(kinds(retry.effects)).toEqual(['unlock-audio', 'start-session']);
  });
  it('gives up at once, as the session does for a missing credential, from connecting', () => {
    const gaveUp = run([session({ name: 'gave_up' })], run([{ type: 'tap-start' }]).state);
    expect(gaveUp.state.retry).toEqual({ attempt: 0, gaveUp: true });
  });
  it('does not take a retry tap while it is still retrying by itself', () => {
    const waiting = run([session({ name: 'waiting', attempt: 1, delayMs: 800 })], live()).state;
    expect(run([{ type: 'tap-retry' }], waiting).effects).toEqual([]);
  });
});

describe('another tablet has the lesson (fenced) and the lesson is over (ended)', () => {
  for (const status of ['fenced', 'ended'] as const) {
    it(`goes ${status} from any live state, closing everything, and then ignores everything`, () => {
      const closing = run([{ type: 'display', asset: 'apple-1' }, { type: 'talk-down' }, session({ name: status })], speakingWithAudio());
      expect(phaseOf(closing.state)).toBe(status);
      expect(micOpen(closing.state)).toBe(false);
      expect(closing.state).toMatchObject({ picture: null, talkHeld: false, playing: false });
      expect(kinds(closing.effects)).toContain('close-mic');
      const after: ScreenEvent[] = [
        { type: 'tap-start' }, { type: 'tap-retry' }, { type: 'pause' }, { type: 'talk-down' }, { type: 'talk-up' },
        session({ name: 'connecting' }), session({ name: 'open' }), session({ name: 'waiting', attempt: 1, delayMs: 1 }), session({ name: 'gave_up' }),
        gateway('listening'), gateway('speaking'), { type: 'audio-chunk' }, { type: 'playback-drained' }, { type: 'child-voice', at: 1 },
        { type: 'display', asset: 'x' }, { type: 'microphone', status: 'denied' },
      ];
      const ignored = run(after, closing.state);
      expect(ignored.state).toEqual(closing.state);
      expect(ignored.effects).toEqual([]);
    });
  }
  it('is fenced while connecting too: the gateway may fence before the first state', () => {
    expect(phaseOf(run([session({ name: 'fenced' })], run([{ type: 'tap-start' }]).state).state)).toBe('fenced');
  });
  it('is fenced while offline too', () => {
    const offline = run([session({ name: 'waiting', attempt: 1, delayMs: 5 })], live()).state;
    expect(phaseOf(run([session({ name: 'fenced' })], offline).state)).toBe('fenced');
  });
});

describe('the microphone', () => {
  it('blocks the lesson when it is refused or lost, closing everything and stopping the session', () => {
    for (const status of ['denied', 'lost'] as const) {
      const blocked = run([{ type: 'microphone', status }], speakingWithAudio());
      expect(phaseOf(blocked.state)).toBe('blocked');
      expect(kinds(blocked.effects).sort()).toEqual(['close-mic', 'flush-playback', 'stop-session']);
      expect(micOpen(blocked.state)).toBe(false);
    }
  });
  it('can be tried again by a grown-up’s tap', () => {
    const blocked = run([{ type: 'microphone', status: 'denied' }], live()).state;
    const retry = run([{ type: 'tap-retry' }], blocked);
    expect(phaseOf(retry.state)).toBe('connecting');
    expect(kinds(retry.effects)).toEqual(['unlock-audio', 'start-session']);
  });
  it('ignores a late answer when the lesson is no longer live', () => {
    for (const state of [INITIAL, run([{ type: 'tap-start' }]).state, run([session({ name: 'waiting', attempt: 1, delayMs: 5 })], live()).state]) {
      expect(run([{ type: 'microphone', status: 'denied' }], state)).toMatchObject({ state, effects: [] });
    }
  });
});

describe('pausing: the page went to the background', () => {
  it('goes back to idle from any running state, closing the microphone and the audio and stopping the session', () => {
    const paused = run([{ type: 'pause' }], speakingWithAudio());
    expect(phaseOf(paused.state)).toBe('idle');
    expect(kinds(paused.effects).sort()).toEqual(['close-mic', 'flush-playback', 'stop-session']);
    expect(paused.state).toEqual(INITIAL);
    expect(kinds(run([{ type: 'pause' }], run([{ type: 'tap-start' }]).state).effects)).toEqual(['stop-session']);
    expect(run([{ type: 'pause' }], INITIAL).effects).toEqual([]);
  });
  it('can start again with a tap', () => {
    const paused = run([{ type: 'pause' }], live()).state;
    expect(kinds(run([{ type: 'tap-start' }], paused).effects)).toEqual(['unlock-audio', 'start-session']);
  });
});

describe('the picture card', () => {
  it('shows what the gateway displays while the lesson is live and clears when it says clear', () => {
    expect(live({ type: 'display', asset: 'apple-1' }).picture).toBe('apple-1');
    expect(live({ type: 'display', asset: 'apple-1' }, { type: 'display', asset: null }).picture).toBeNull();
  });
  it('shows nothing before the lesson is live', () => {
    expect(run([{ type: 'display', asset: 'apple-1' }], run([{ type: 'tap-start' }]).state).state.picture).toBeNull();
  });
});

describe('the reducer is a function', () => {
  it('returns the same state and effects for the same state and event', () => {
    const state = speakingWithAudio();
    const event: ScreenEvent = { type: 'talk-down' };
    expect(reduce(state, event)).toEqual(reduce(state, event));
  });
  it('does not change the state it is given', () => {
    const state = speakingWithAudio();
    const before = structuredClone(state);
    reduce(state, { type: 'talk-down' });
    reduce(state, session({ name: 'fenced' }));
    expect(state).toEqual(before);
  });
  it('names a phase of the closed set for every state it can be in', () => {
    expect([...PHASES].sort()).toEqual(['blocked', 'connecting', 'ended', 'fenced', 'idle', 'listening', 'offline', 'speaking', 'thinking']);
  });
});

// --- every event sequence -----------------------------------------------------------------------------------------------

type Template =
  | { type: 'tap-start' } | { type: 'tap-retry' } | { type: 'pause' } | { type: 'talk-down' } | { type: 'talk-up' }
  | { type: 'session'; status: SessionStatus }
  | { type: 'gateway-state'; state: 'listening' | 'thinking' | 'speaking' }
  | { type: 'display'; asset: string | null } | { type: 'audio-chunk' } | { type: 'playback-drained' } | { type: 'child-voice' }
  | { type: 'microphone'; status: 'denied' | 'lost' };

const template: fc.Arbitrary<Template> = fc.oneof(
  { weight: 2, arbitrary: fc.constant<Template>({ type: 'tap-start' }) },
  { weight: 1, arbitrary: fc.constant<Template>({ type: 'tap-retry' }) },
  { weight: 1, arbitrary: fc.constant<Template>({ type: 'pause' }) },
  { weight: 3, arbitrary: fc.constant<Template>({ type: 'talk-down' }) },
  { weight: 3, arbitrary: fc.constant<Template>({ type: 'talk-up' }) },
  { weight: 2, arbitrary: fc.constantFrom<SessionStatus>({ name: 'connecting' }, { name: 'open' }, { name: 'stopped' }, { name: 'idle' }).map<Template>((status) => ({ type: 'session', status })) },
  { weight: 2, arbitrary: fc.integer({ min: 1, max: 4 }).map<Template>((attempt) => ({ type: 'session', status: { name: 'waiting', attempt, delayMs: 100 * attempt } })) },
  { weight: 1, arbitrary: fc.constantFrom<SessionStatus>({ name: 'gave_up' }, { name: 'fenced' }, { name: 'ended' }).map<Template>((status) => ({ type: 'session', status })) },
  { weight: 8, arbitrary: fc.constantFrom<'listening' | 'thinking' | 'speaking'>('listening', 'thinking', 'speaking').map<Template>((state) => ({ type: 'gateway-state', state })) },
  { weight: 3, arbitrary: fc.constantFrom<string | null>('apple-1', null).map<Template>((asset) => ({ type: 'display', asset })) },
  { weight: 10, arbitrary: fc.constant<Template>({ type: 'audio-chunk' }) },
  { weight: 4, arbitrary: fc.constant<Template>({ type: 'playback-drained' }) },
  { weight: 6, arbitrary: fc.constant<Template>({ type: 'child-voice' }) },
  { weight: 1, arbitrary: fc.constantFrom<'denied' | 'lost'>('denied', 'lost').map<Template>((status) => ({ type: 'microphone', status })) },
);

interface Ghost { micLive: boolean; playbackActive: boolean; held: boolean; sessionRunning: boolean }

describe('every sequence of events, by an effect model that does what the effects say', () => {
  const seen = { live: 0, speaking: 0, playing: 0, tail: 0, tailMuted: 0, bargeFlush: 0, buttonFlush: 0, offline: 0, gaveUp: 0, fenced: 0, ended: 0, blocked: 0, paused: 0, picture: 0, held: 0, dropped: 0 };

  it('keeps every guarantee of the screen on every run', () => {
    fc.assert(
      fc.property(
        fc.array(template, { minLength: 10, maxLength: 120, size: 'max' }),
        fc.array(fc.integer({ min: 0, max: 700 }), { minLength: 1, maxLength: 20 }),
        fc.boolean(),
        (events, deltas, begin) => {
          const sequence: Template[] = begin ? [{ type: 'tap-start' }, { type: 'gateway-state', state: 'listening' }, ...events] : events;
          let state = INITIAL;
          const ghost: Ghost = { micLive: false, playbackActive: false, held: false, sessionRunning: false };
          let clock = 0;
          let terminal: ScreenState | null = null;
          sequence.forEach((raw, index) => {
            clock += deltas[index % deltas.length] as number;
            const event = (raw.type === 'gateway-state' ? { ...raw, at: clock } : raw.type === 'child-voice' ? { ...raw, at: clock } : raw) as ScreenEvent;
            const before = state;
            const [next, effects] = reduce(state, event); // never throws: the property fails if it does
            // the effects are what the shell will do: apply them to the ghost, checking each against what the ghost holds
            for (const effect of effects) {
              switch (effect.kind) {
                case 'open-mic': expect(ghost.micLive).toBe(false); ghost.micLive = true; break;
                case 'close-mic': expect(ghost.micLive).toBe(true); ghost.micLive = false; ghost.held = false; break; // the connection ends with the live state: nothing is held at the gateway
                case 'play-chunk': ghost.playbackActive = true; break;
                case 'flush-playback': ghost.playbackActive = false; break;
                case 'send-talk':
                  expect(ghost.held).toBe(!effect.down); // down only when up, up only when down
                  ghost.held = effect.down;
                  break;
                case 'start-session': expect(ghost.sessionRunning).toBe(false); ghost.sessionRunning = true; break;
                case 'stop-session': ghost.sessionRunning = false; break;
                case 'unlock-audio': case 'drop-chunk': break;
              }
            }
            if (event.type === 'playback-drained') ghost.playbackActive = false; // the player says it has played out
            if (event.type === 'session' && ['gave_up', 'fenced', 'ended', 'stopped'].includes(event.status.name)) ghost.sessionRunning = false;
            state = next;
            const phase = phaseOf(state);

            // 1. a defined state, always
            expect(PHASES).toContain(phase);
            // 2. the microphone is open in exactly the live states, and the effects agree with the state
            expect(micOpen(state)).toBe(phase === 'listening' || phase === 'thinking' || phase === 'speaking');
            expect(ghost.micLive).toBe(micOpen(state));
            // 3. the tutor's audio plays only while the screen says speaking, and what the effects played is what the state says is playing:
            //    listening and speaking never overlap (a barge-in flushes in the very step that changes the phase)
            expect(ghost.playbackActive).toBe(state.playing);
            if (ghost.playbackActive) expect(phase).toBe('speaking');
            if (phase === 'listening' || phase === 'thinking') expect(ghost.playbackActive).toBe(false);
            // 4. no phantom speaking: the screen speaks only when the gateway says so or audio is playing
            if (phase === 'speaking') expect(state.gateway === 'speaking' || state.playing).toBe(true);
            // 5. the muted microphone is the tail of the tutor's own audio, and nothing else
            if (captureMuted(state)) expect(phase === 'speaking' && state.gateway !== 'speaking' && state.playing).toBe(true);
            // 6. the talk button is held only in a live state, and the gateway has been told exactly what the state holds
            if (state.talkHeld) expect(micOpen(state)).toBe(true);
            expect(ghost.held).toBe(state.talkHeld);
            // 7. the picture and the retry data exist only where they belong
            if (state.picture !== null) expect(micOpen(state)).toBe(true);
            expect(state.retry !== null).toBe(phase === 'offline');
            // 8. a session is started only when none is running, and never after fencing or the end
            if (terminal !== null) {
              expect(effects).toEqual([]);
              expect(state).toBe(terminal);
            }
            if (phase === 'fenced' || phase === 'ended') terminal ??= state;
            // 9. a barge-in flushes in the step that changes the phase from speaking to listening or thinking with audio queued
            if (event.type !== 'playback-drained' && phaseOf(before) === 'speaking' && before.playing && (phase === 'listening' || phase === 'thinking')) {
              expect(effects.some((e) => e.kind === 'flush-playback')).toBe(true);
            }
            // 10. the effects are deterministic
            expect(reduce(before, event)[1]).toEqual(effects);

            // what the run reached
            if (micOpen(state)) seen.live += 1;
            if (phase === 'speaking') seen.speaking += 1;
            if (state.playing) seen.playing += 1;
            if (phase === 'speaking' && state.gateway !== 'speaking') seen.tail += 1;
            if (captureMuted(state)) seen.tailMuted += 1;
            if (event.type === 'gateway-state' && effects.some((e) => e.kind === 'flush-playback')) seen.bargeFlush += 1;
            if (event.type === 'talk-down' && effects.some((e) => e.kind === 'flush-playback')) seen.buttonFlush += 1;
            if (phase === 'offline') seen.offline += 1;
            if (state.retry?.gaveUp) seen.gaveUp += 1;
            if (phase === 'fenced') seen.fenced += 1;
            if (phase === 'ended') seen.ended += 1;
            if (phase === 'blocked') seen.blocked += 1;
            if (event.type === 'pause' && effects.length > 0) seen.paused += 1;
            if (state.picture !== null) seen.picture += 1;
            if (state.talkHeld) seen.held += 1;
            if (event.type === 'audio-chunk' && effects.some((e) => e.kind === 'drop-chunk')) seen.dropped += 1;
          });
        },
      ),
      { numRuns: 400 },
    );
    // the property was not vacuous: every situation it speaks about was reached
    for (const [situation, count] of Object.entries(seen)) expect([situation, count > 0]).toEqual([situation, true]);
  });
});
