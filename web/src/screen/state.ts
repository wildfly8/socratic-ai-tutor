/**
 * The talk screen's state machine (specs/006-voice T035): a pure reducer from events to the next state and the effects the
 * shell must perform, in order, as `VoiceConnection` does on the gateway's side. The screen shows what the child sees and
 * decides what the tablet's microphone and speaker do; the gateway still decides the lesson's turns (VOX-D14).
 *
 * What it guarantees, for every sequence of events (`tests/screen/state.test.ts` checks each against an effect model):
 *  1. the phase is always one of `PHASES`;
 *  2. the microphone is open exactly in the live phases (listening, thinking, speaking): never before the gateway has
 *     answered, while offline, after fencing or the end, or in the background;
 *  3. the tutor's audio plays only while the screen says speaking, and listening and speaking never overlap except as a
 *     barge-in, which stops the audio in the very step that changes the phase;
 *  4. while the tablet still plays audio that the gateway has finished sending (the natural end of a sentence), the screen
 *     keeps speaking, and the microphone is muted (`captureMuted`: silence is sent in its place), so that the tutor's own
 *     voice never reaches recognition (VOX-I1 at the tablet's edge);
 *  5. fenced and ended are final: every later event is ignored, no effect is ever produced;
 *  6. a session is started only when none is running, the talk button is said down only when up and up only when down.
 *
 * How a barge-in is told from the natural end: the gateway says `listening` both when it has finished sending the
 * tutor's words and when it has stopped them because the child spoke, and the tablet may still hold seconds of audio. The
 * tablet hears the child itself (`child-voice`, `voice.ts`): `listening` or `thinking` with audio queued and the child's
 * voice heard since the sentence began and within `BARGE_IN_WINDOW_MS` of the gateway's word (or the talk button held) is a
 * barge-in and the queue is flushed on the spot;
 * otherwise the sentence is played to its end. The tablet never stops the tutor on its own detection alone while the
 * gateway says the tutor is speaking: a false detection would cut a sentence that the gateway believes is being heard.
 */

import type { SessionStatus } from '../client/session';
import type { GatewayState } from '../protocol/messages';

export type Mode = 'idle' | 'connecting' | 'live' | 'offline' | 'blocked' | 'fenced' | 'ended';
export type Phase = 'idle' | 'connecting' | 'listening' | 'thinking' | 'speaking' | 'offline' | 'blocked' | 'fenced' | 'ended';
export const PHASES: readonly Phase[] = ['idle', 'connecting', 'listening', 'thinking', 'speaking', 'offline', 'blocked', 'fenced', 'ended'];

/** The child's voice, heard this recently when the gateway says `listening`, makes it a barge-in (about three times the gateway's decision time). */
export const BARGE_IN_WINDOW_MS = 1000;

export interface ScreenState {
  readonly mode: Mode;
  /** The gateway's latest state on this connection; null until it has spoken. */
  readonly gateway: GatewayState | null;
  /** Tutor audio is queued or playing on this tablet. */
  readonly playing: boolean;
  /** The child broke in with the button: the tutor's audio on its way is dropped until the gateway speaks again. */
  readonly interrupted: boolean;
  readonly talkHeld: boolean;
  readonly picture: string | null;
  /** When the child's voice was last heard on this tablet (the shell's clock, milliseconds). */
  readonly lastVoiceAt: number | null;
  readonly retry: { readonly attempt: number; readonly gaveUp: boolean } | null;
}

export const INITIAL: ScreenState = {
  mode: 'idle',
  gateway: null,
  playing: false,
  interrupted: false,
  talkHeld: false,
  picture: null,
  lastVoiceAt: null,
  retry: null,
};

export type ScreenEvent =
  | { readonly type: 'tap-start' }
  | { readonly type: 'tap-retry' }
  | { readonly type: 'pause' }
  | { readonly type: 'talk-down' }
  | { readonly type: 'talk-up' }
  | { readonly type: 'session'; readonly status: SessionStatus }
  | { readonly type: 'gateway-state'; readonly state: GatewayState; readonly at: number }
  | { readonly type: 'display'; readonly asset: string | null }
  | { readonly type: 'audio-chunk' }
  | { readonly type: 'playback-drained' }
  | { readonly type: 'child-voice'; readonly at: number }
  | { readonly type: 'microphone'; readonly status: 'denied' | 'lost' };

export type Effect =
  | { readonly kind: 'unlock-audio' }
  | { readonly kind: 'start-session' }
  | { readonly kind: 'stop-session' }
  | { readonly kind: 'open-mic' }
  | { readonly kind: 'close-mic' }
  | { readonly kind: 'send-talk'; readonly down: boolean }
  | { readonly kind: 'play-chunk' }
  | { readonly kind: 'drop-chunk' }
  | { readonly kind: 'flush-playback' };

type Step = readonly [ScreenState, readonly Effect[]];

// --- what the screen reads from a state ----------------------------------------------------------------------------------

export function phaseOf(state: ScreenState): Phase {
  if (state.mode !== 'live') return state.mode;
  if (state.playing) return 'speaking'; // audio is playing, whatever the gateway says (the tail of a sentence)
  if (state.interrupted) return 'listening'; // the child has the floor; the gateway will confirm
  return state.gateway ?? 'listening';
}

export const micOpen = (state: ScreenState): boolean => state.mode === 'live';
export const talkEnabled = (state: ScreenState): boolean => state.mode === 'live';

/** The tail of a sentence is playing though the gateway has finished: what the microphone hears is the tablet's own voice. */
export const captureMuted = (state: ScreenState): boolean => state.mode === 'live' && state.playing && state.gateway !== 'speaking';

// --- the reducer ---------------------------------------------------------------------------------------------------

const none: readonly Effect[] = [];
const stay = (state: ScreenState): Step => [state, none];

function recentVoice(at: number, lastVoiceAt: number | null): boolean {
  return lastVoiceAt !== null && at - lastVoiceAt <= BARGE_IN_WINDOW_MS;
}

/** What the screen closes when it leaves the live phases. */
function leaving(state: ScreenState): Effect[] {
  const effects: Effect[] = [];
  if (state.playing) effects.push({ kind: 'flush-playback' });
  if (state.mode === 'live') effects.push({ kind: 'close-mic' });
  return effects;
}

function going(state: ScreenState, mode: Mode, retry: ScreenState['retry'], more: readonly Effect[] = none): Step {
  return [{ ...INITIAL, mode, retry }, [...leaving(state), ...more]];
}

export function reduce(state: ScreenState, event: ScreenEvent): Step {
  if (state.mode === 'fenced' || state.mode === 'ended') return stay(state); // final

  switch (event.type) {
    case 'tap-start':
      return state.mode === 'idle' ? [{ ...INITIAL, mode: 'connecting' }, [{ kind: 'unlock-audio' }, { kind: 'start-session' }]] : stay(state);

    case 'tap-retry': {
      const again = state.mode === 'blocked' || (state.mode === 'offline' && state.retry?.gaveUp === true);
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
      const effects: Effect[] = state.playing ? [{ kind: 'flush-playback' }] : [];
      effects.push({ kind: 'send-talk', down: true });
      return [{ ...state, talkHeld: true, playing: false, interrupted: state.interrupted || state.gateway === 'speaking' }, effects];
    }

    case 'talk-up':
      return state.mode === 'live' && state.talkHeld ? [{ ...state, talkHeld: false }, [{ kind: 'send-talk', down: false }]] : stay(state);

    case 'audio-chunk':
      if (state.mode === 'live' && state.gateway === 'speaking' && !state.interrupted) return [{ ...state, playing: true }, [{ kind: 'play-chunk' }]];
      return [state, [{ kind: 'drop-chunk' }]];

    case 'playback-drained':
      return state.mode === 'live' && state.playing ? [{ ...state, playing: false }, none] : stay(state);

    case 'child-voice': {
      if (state.mode !== 'live') return stay(state);
      const heard = { ...state, lastVoiceAt: event.at };
      if (state.playing && state.gateway !== 'speaking') return [{ ...heard, playing: false }, [{ kind: 'flush-playback' }]]; // over the tail
      return [heard, none];
    }

    case 'display':
      return state.mode === 'live' && state.picture !== event.asset ? [{ ...state, picture: event.asset }, none] : stay(state);

    case 'microphone':
      return state.mode === 'live' ? going(state, 'blocked', null, [{ kind: 'stop-session' }]) : stay(state);
  }
}

function onSession(state: ScreenState, status: SessionStatus): Step {
  const running = state.mode === 'connecting' || state.mode === 'live' || state.mode === 'offline';
  if (!running) return stay(state); // idle and blocked have no session to hear from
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
    return [{ ...INITIAL, mode: 'live', gateway: next, picture: null }, [{ kind: 'open-mic' }]];
  }
  if (state.mode !== 'live') return stay(state);
  // the gateway has spoken: its word replaces what was assumed, and a new sentence starts the evidence of a barge-in afresh
  const begins = next === 'speaking' && state.gateway !== 'speaking';
  const heard = { ...state, gateway: next, interrupted: false, lastVoiceAt: begins ? null : state.lastVoiceAt };
  if (next === 'speaking' || !state.playing) return [heard, none];
  if (state.talkHeld || recentVoice(at, state.lastVoiceAt)) return [{ ...heard, playing: false }, [{ kind: 'flush-playback' }]]; // a barge-in
  return [heard, none]; // the natural end: the sentence is played out, the microphone muted meanwhile
}
