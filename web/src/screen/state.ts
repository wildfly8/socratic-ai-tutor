/**
 * The talk screen's state machine (specs/006-voice T035, T105): a pure reducer from events to the next state and the effects
 * the shell must perform, in order, as `VoiceConnection` does on the gateway's side. The screen shows what the learner sees
 * and decides what the client's microphone and speaker do; the gateway still decides the lesson's turns (VOX-D14).
 *
 * What it guarantees, for every sequence of events (`tests/screen/state.test.ts` checks each against an effect model):
 *  1. the phase is always one of `PHASES`;
 *  2. the microphone is open exactly in the live phases (listening, thinking, speaking): never before the gateway has
 *     answered, while offline, after fencing or the end, when it is refused or lost, or in the background (VOX-D16);
 *  3. the tutor's audio plays only while the tutor is speaking as the learner can tell (`activityOf`), and listening and
 *     speaking never overlap except as a barge-in, which stops the audio in the very step that changes the phase;
 *  4. while the client still plays audio that the gateway has finished sending (the natural end of a sentence), the screen
 *     keeps speaking, and the microphone is muted (`captureMuted`: silence is sent in its place), so that the tutor's own
 *     voice never reaches recognition (VOX-I1 at the client's edge);
 *  5. fenced and ended are final: every later event is ignored, no effect is ever produced;
 *  6. a session is started only when none is running, the talk button is said down only when up and up only when down;
 *  7. a typed message and Stop are sent only while the connection is up (the live phases and `blocked`), and each stops the
 *     tutor's audio on the client in the same step, as the gateway stops its stream (VOX-D24: a contribution is a barge-in);
 *  8. `blocked` (the microphone is refused or lost) keeps the connection: the lesson goes on by typing and the tutor's
 *     voice still plays, but the microphone stays closed and the talk button is not offered (VOX-D16); only a deliberate
 *     retry opens the microphone again.
 *
 * How a barge-in by voice is told from the natural end: the gateway says `listening` both when it has finished sending the
 * tutor's words and when it has stopped them because the learner spoke, and the client may still hold seconds of audio. The
 * client hears the learner itself (`learner-voice`, `voice.ts`): `listening` or `thinking` with audio queued and the learner's
 * voice heard since the sentence began and within `BARGE_IN_WINDOW_MS` of the gateway's word (or the talk button held) is a
 * barge-in and the queue is flushed on the spot; otherwise the sentence is played to its end. The client never stops the
 * tutor on its own detection alone while the gateway says the tutor is speaking: a false detection would cut a sentence
 * that the gateway believes is being heard. A typed message and Stop need no such guess: they are the learner's own
 * action, and the queue is flushed at once.
 */

import type { SessionStatus } from '../client/session';
import type { GatewayState } from '../protocol/messages';

export type Mode = 'idle' | 'connecting' | 'live' | 'offline' | 'blocked' | 'fenced' | 'ended';
export type Phase = 'idle' | 'connecting' | 'listening' | 'thinking' | 'speaking' | 'offline' | 'blocked' | 'fenced' | 'ended';
export const PHASES: readonly Phase[] = ['idle', 'connecting', 'listening', 'thinking', 'speaking', 'offline', 'blocked', 'fenced', 'ended'];

/** What the tutor is doing, as the learner can tell: the gateway's three states, corrected by what plays on this client. */
export type Activity = GatewayState;

/** The learner's voice, heard this recently when the gateway says `listening`, makes it a barge-in (about three times the gateway's decision time). */
export const BARGE_IN_WINDOW_MS = 1000;

export interface ScreenState {
  readonly mode: Mode;
  /** The gateway's latest state on this connection; null until it has spoken. */
  readonly gateway: GatewayState | null;
  /** Tutor audio is queued or playing on this client. */
  readonly playing: boolean;
  /** The learner broke in (the button, a typed message, Stop): the tutor's audio on its way is dropped until the gateway speaks again. */
  readonly interrupted: boolean;
  readonly talkHeld: boolean;
  /** Stop was pressed and the lesson has not yet answered: the control is not offered twice. */
  readonly stopping: boolean;
  /** When the learner's voice was last heard on this client (the shell's clock, milliseconds). */
  readonly lastVoiceAt: number | null;
  readonly retry: { readonly attempt: number; readonly gaveUp: boolean } | null;
}

export const INITIAL: ScreenState = {
  mode: 'idle',
  gateway: null,
  playing: false,
  interrupted: false,
  talkHeld: false,
  stopping: false,
  lastVoiceAt: null,
  retry: null,
};

export type ScreenEvent =
  | { readonly type: 'tap-start' }
  | { readonly type: 'tap-retry' }
  | { readonly type: 'pause' }
  | { readonly type: 'talk-down' }
  | { readonly type: 'talk-up' }
  | { readonly type: 'submit-text'; readonly text: string; readonly pasted: boolean }
  | { readonly type: 'press-stop' }
  | { readonly type: 'session'; readonly status: SessionStatus }
  | { readonly type: 'gateway-state'; readonly state: GatewayState; readonly at: number }
  | { readonly type: 'audio-chunk' }
  | { readonly type: 'playback-drained' }
  | { readonly type: 'learner-voice'; readonly at: number }
  | { readonly type: 'microphone'; readonly status: 'denied' | 'lost' };

export type Effect =
  | { readonly kind: 'unlock-audio' }
  | { readonly kind: 'start-session' }
  | { readonly kind: 'stop-session' }
  | { readonly kind: 'open-mic' }
  | { readonly kind: 'close-mic' }
  | { readonly kind: 'send-talk'; readonly down: boolean }
  | { readonly kind: 'send-text'; readonly text: string; readonly pasted: boolean }
  | { readonly kind: 'send-stop' }
  | { readonly kind: 'play-chunk' }
  | { readonly kind: 'drop-chunk' }
  | { readonly kind: 'flush-playback' };

type Step = readonly [ScreenState, readonly Effect[]];

// --- what the screen reads from a state ----------------------------------------------------------------------------------

/** The connection to the gateway is up and has answered: the live phases, and `blocked`, which keeps it. */
export const connected = (state: ScreenState): boolean => state.mode === 'live' || state.mode === 'blocked';

export function activityOf(state: ScreenState): Activity | null {
  if (!connected(state)) return null;
  if (state.playing) return 'speaking'; // audio is playing, whatever the gateway says (the tail of a sentence)
  if (state.interrupted) return 'listening'; // the learner has the floor; the gateway will confirm
  return state.gateway ?? 'listening';
}

export function phaseOf(state: ScreenState): Phase {
  if (state.mode !== 'live') return state.mode;
  return activityOf(state) ?? 'listening';
}

export const micOpen = (state: ScreenState): boolean => state.mode === 'live';
export const talkEnabled = (state: ScreenState): boolean => state.mode === 'live';
/** Typed messages need no microphone: they go wherever the connection is up. */
export const typedEnabled = (state: ScreenState): boolean => connected(state);
export const stopEnabled = (state: ScreenState): boolean => connected(state) && !state.stopping;

/** The tail of a sentence is playing though the gateway has finished: what the microphone hears is the client's own voice. */
export const captureMuted = (state: ScreenState): boolean => state.mode === 'live' && state.playing && state.gateway !== 'speaking';

// --- the reducer ---------------------------------------------------------------------------------------------------

const none: readonly Effect[] = [];
const stay = (state: ScreenState): Step => [state, none];

function recentVoice(at: number, lastVoiceAt: number | null): boolean {
  return lastVoiceAt !== null && at - lastVoiceAt <= BARGE_IN_WINDOW_MS;
}

/** What the screen closes when it leaves the connected phases. */
function leaving(state: ScreenState): Effect[] {
  const effects: Effect[] = [];
  if (state.playing) effects.push({ kind: 'flush-playback' });
  if (state.mode === 'live') effects.push({ kind: 'close-mic' });
  return effects;
}

function going(state: ScreenState, mode: Mode, retry: ScreenState['retry'], more: readonly Effect[] = none): Step {
  return [{ ...INITIAL, mode, retry }, [...leaving(state), ...more]];
}

/** The learner's own action while the tutor may be speaking: what plays is flushed, and what is on its way is dropped until the gateway speaks again. */
function breakIn(state: ScreenState): { readonly state: ScreenState; readonly effects: Effect[] } {
  const effects: Effect[] = state.playing ? [{ kind: 'flush-playback' }] : [];
  return { state: { ...state, playing: false, interrupted: state.interrupted || state.gateway === 'speaking' }, effects };
}

export function reduce(state: ScreenState, event: ScreenEvent): Step {
  if (state.mode === 'fenced' || state.mode === 'ended') return stay(state); // final

  switch (event.type) {
    case 'tap-start':
      return state.mode === 'idle' ? [{ ...INITIAL, mode: 'connecting' }, [{ kind: 'unlock-audio' }, { kind: 'start-session' }]] : stay(state);

    case 'tap-retry': {
      if (state.mode === 'blocked') {
        return [{ ...state, mode: 'live', talkHeld: false, lastVoiceAt: null }, [{ kind: 'unlock-audio' }, { kind: 'open-mic' }]]; // the connection is up: only the microphone is asked again
      }
      const again = state.mode === 'offline' && state.retry?.gaveUp === true;
      return again ? [{ ...INITIAL, mode: 'connecting' }, [{ kind: 'unlock-audio' }, { kind: 'start-session' }]] : stay(state);
    }

    case 'pause':
      if (state.mode === 'idle') return stay(state);
      return going(state, 'idle', null, [{ kind: 'stop-session' }]);

    case 'session':
      return onSession(state, event.status);

    case 'gateway-state':
      return onGatewayState(state, event.state, event.at);

    case 'talk-down': {
      if (state.mode !== 'live' || state.talkHeld) return stay(state);
      const broke = breakIn(state);
      return [{ ...broke.state, talkHeld: true }, [...broke.effects, { kind: 'send-talk', down: true }]];
    }

    case 'talk-up':
      return state.mode === 'live' && state.talkHeld ? [{ ...state, talkHeld: false }, [{ kind: 'send-talk', down: false }]] : stay(state);

    case 'submit-text': {
      if (!connected(state)) return stay(state);
      const broke = breakIn(state);
      return [broke.state, [...broke.effects, { kind: 'send-text', text: event.text, pasted: event.pasted }]];
    }

    case 'press-stop': {
      if (!stopEnabled(state)) return stay(state);
      const broke = breakIn(state);
      return [{ ...broke.state, stopping: true }, [...broke.effects, { kind: 'send-stop' }]];
    }

    case 'audio-chunk':
      if (connected(state) && state.gateway === 'speaking' && !state.interrupted) return [{ ...state, playing: true }, [{ kind: 'play-chunk' }]];
      return [state, [{ kind: 'drop-chunk' }]];

    case 'playback-drained':
      return connected(state) && state.playing ? [{ ...state, playing: false }, none] : stay(state);

    case 'learner-voice': {
      if (state.mode !== 'live') return stay(state);
      const heard = { ...state, lastVoiceAt: event.at };
      if (state.playing && state.gateway !== 'speaking') return [{ ...heard, playing: false }, [{ kind: 'flush-playback' }]]; // over the tail
      return [heard, none];
    }

    case 'microphone': {
      if (state.mode !== 'live') return stay(state);
      const effects: Effect[] = [{ kind: 'close-mic' }];
      if (state.talkHeld) effects.push({ kind: 'send-talk', down: false }); // the connection goes on: the gateway must not be left holding an utterance open
      return [{ ...state, mode: 'blocked', talkHeld: false, lastVoiceAt: null }, effects];
    }
  }
}

function onSession(state: ScreenState, status: SessionStatus): Step {
  const running = state.mode === 'connecting' || state.mode === 'live' || state.mode === 'blocked' || state.mode === 'offline';
  if (!running) return stay(state); // idle has no session to hear from
  switch (status.name) {
    case 'waiting':
      return going(state, 'offline', { attempt: status.attempt, gaveUp: false });
    case 'gave_up':
      return going(state, 'offline', { attempt: state.retry?.attempt ?? 0, gaveUp: true });
    case 'fenced':
      return going(state, 'fenced', null);
    case 'ended':
      return going(state, 'ended', null);
    default:
      return stay(state); // connecting, open, stopped, idle: the first state of the gateway is what makes the screen live
  }
}

function onGatewayState(state: ScreenState, next: GatewayState, at: number): Step {
  if (state.mode === 'connecting' || state.mode === 'offline') {
    return [{ ...INITIAL, mode: 'live', gateway: next }, [{ kind: 'open-mic' }]];
  }
  if (!connected(state)) return stay(state);
  // the gateway has spoken: its word replaces what was assumed, and a new sentence starts the evidence of a barge-in afresh
  const begins = next === 'speaking' && state.gateway !== 'speaking';
  const heard = {
    ...state,
    gateway: next,
    interrupted: false,
    stopping: next === 'listening' ? false : state.stopping, // the lesson has answered Stop and is listening again
    lastVoiceAt: begins ? null : state.lastVoiceAt,
  };
  if (next === 'speaking' || !state.playing) return [heard, none];
  if (state.talkHeld || recentVoice(at, state.lastVoiceAt)) return [{ ...heard, playing: false }, [{ kind: 'flush-playback' }]]; // a barge-in
  return [heard, none]; // the natural end: the sentence is played out, the microphone muted meanwhile
}
