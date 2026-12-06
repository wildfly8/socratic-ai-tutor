/**
 * The talk screen's shell: it joins the gateway session, the browser's audio and the pure reducer (`state.ts`), performs
 * the reducer's effects in order, and gives React a small stable view to read. Everything the client does with the
 * microphone and the speaker is decided in the reducer; this class only does it.
 *
 * Nothing here keeps audio: a frame goes from the microphone to the socket and is dropped, the tutor's chunk goes from the
 * socket to the player and is dropped, and no log line is written. The words are kept in one place and for one purpose:
 * the transcript that the learner may show, in this page's memory, bounded, and gone with the page (FR-VOX-14, VOX-D18).
 */

import type { AudioPorts } from '../audio/webaudio';
import { VoiceDetector, type VoiceConfig, DEFAULT_VOICE } from '../audio/voice';
import type { GatewaySession, SessionEvent } from '../client/session';
import { PcmReassembler, bytesToPcm16 } from '../protocol/audio';
import { textError, type TextError } from '../protocol/encode';
import { EMPTY_TRANSCRIPT, appendCaption, type TranscriptEntry } from './transcript';
import {
  INITIAL,
  activityOf,
  captureMuted,
  micOpen,
  phaseOf,
  reduce,
  stopEnabled,
  talkEnabled,
  typedEnabled,
  type Activity,
  type Effect,
  type Phase,
  type ScreenEvent,
  type ScreenState,
} from './state';

/**
 * How long the tutor waits through a pause before it takes the learner to have finished (VOX-D23): quick, standard or
 * patient. The gateway's silence window is what changes (about 1.2, 2 and 3.5 seconds, provisional until VOX-Q18); the page
 * only names the choice and tells whoever holds it.
 */
export type WindowSetting = 'quick' | 'standard' | 'patient';
export const WINDOW_SETTINGS: readonly WindowSetting[] = ['quick', 'standard', 'patient'];

/**
 * Where the learner's choice of window lives: the account's settings or the session's start (VOX-Q18, open), since the page
 * keeps nothing. Without one the screen offers no choice and the gateway's configured window applies.
 */
export interface WindowChoicePort {
  readonly current: WindowSetting;
  choose(setting: WindowSetting): void;
}

export interface ControllerDeps {
  readonly audio: AudioPorts;
  /** Builds the gateway session, or says there is no gateway to connect to (a page that is not served by one). */
  readonly createSession: (onEvent: (event: SessionEvent) => void) => GatewaySession | null;
  readonly now: () => number;
  readonly voice?: VoiceConfig;
  readonly windowChoice?: WindowChoicePort;
}

/** What became of a typed message: it went, or why it did not (the draft stays with the learner then). */
export type SubmitResult = 'sent' | TextError | 'not_connected' | 'failed';

export interface ScreenView {
  readonly phase: Phase;
  /** What the tutor is doing while the connection is up (also in `blocked`, which keeps it); null otherwise. */
  readonly activity: Activity | null;
  readonly micOpen: boolean;
  readonly talkEnabled: boolean;
  readonly talkHeld: boolean;
  readonly typedEnabled: boolean;
  readonly stopEnabled: boolean;
  readonly stopping: boolean;
  readonly retry: ScreenState['retry'];
  readonly transcript: readonly TranscriptEntry[];
  /** The learner's choice of silence window, when the account holds it; null when the screen offers none. */
  readonly windowChoice: { readonly current: WindowSetting } | null;
}

const LEVEL_INTERVAL_MS = 50;
const NO_CHUNK = new Uint8Array(0);

function viewOf(state: ScreenState, transcript: readonly TranscriptEntry[], window: WindowSetting | null): ScreenView {
  return {
    phase: phaseOf(state),
    activity: activityOf(state),
    micOpen: micOpen(state),
    talkEnabled: talkEnabled(state),
    talkHeld: state.talkHeld,
    typedEnabled: typedEnabled(state),
    stopEnabled: stopEnabled(state),
    stopping: state.stopping,
    retry: state.retry,
    transcript,
    windowChoice: window === null ? null : { current: window },
  };
}

function sameView(a: ScreenView, b: ScreenView): boolean {
  return (
    a.phase === b.phase && a.activity === b.activity && a.micOpen === b.micOpen && a.talkEnabled === b.talkEnabled && a.talkHeld === b.talkHeld &&
    a.typedEnabled === b.typedEnabled && a.stopEnabled === b.stopEnabled && a.stopping === b.stopping && a.transcript === b.transcript &&
    a.windowChoice?.current === b.windowChoice?.current && (a.windowChoice === null) === (b.windowChoice === null) &&
    a.retry?.attempt === b.retry?.attempt && a.retry?.gaveUp === b.retry?.gaveUp && (a.retry === null) === (b.retry === null)
  );
}

export class TalkController {
  readonly #audio: AudioPorts;
  readonly #createSession: ControllerDeps['createSession'];
  readonly #now: () => number;
  readonly #detector: VoiceDetector;
  readonly #reassembler = new PcmReassembler();
  readonly #listeners = new Set<() => void>();
  readonly #levelListeners = new Set<(level: number) => void>();
  readonly #windowChoice: WindowChoicePort | null;
  #state: ScreenState = INITIAL;
  #transcript: readonly TranscriptEntry[] = EMPTY_TRANSCRIPT;
  #window: WindowSetting | null;
  #view: ScreenView;
  #session: GatewaySession | null = null;
  #sent: SubmitResult = 'failed'; // what the last `send-text` effect achieved; read by `submitText` right after the reducer ran
  #chunk: Uint8Array = NO_CHUNK;
  #micToken = 0;
  #micStop: (() => void) | null = null;
  #lastLevelAt = Number.NEGATIVE_INFINITY;

  constructor(deps: ControllerDeps) {
    this.#audio = deps.audio;
    this.#createSession = deps.createSession;
    this.#now = deps.now;
    this.#detector = new VoiceDetector(deps.voice ?? DEFAULT_VOICE);
    this.#windowChoice = deps.windowChoice ?? null;
    this.#window = deps.windowChoice?.current ?? null;
    this.#view = viewOf(INITIAL, this.#transcript, this.#window);
    this.#audio.setOnDrained(() => this.#dispatch({ type: 'playback-drained' }));
  }

  // --- what the screen reads ---------------------------------------------------------------------------------------

  getView = (): ScreenView => this.#view;

  subscribe = (listener: () => void): (() => void) => {
    this.#listeners.add(listener);
    return () => {
      this.#listeners.delete(listener);
    };
  };

  /** The microphone's level from 0 to 1, about twenty times a second while the microphone is open. */
  subscribeLevel = (listener: (level: number) => void): (() => void) => {
    this.#levelListeners.add(listener);
    return () => {
      this.#levelListeners.delete(listener);
    };
  };

  toJSON(): { phase: Phase } {
    return { phase: this.#view.phase };
  }

  // --- what the learner and the page do -----------------------------------------------------------------------------

  start(): void {
    this.#dispatch({ type: 'tap-start' });
  }
  retry(): void {
    this.#dispatch({ type: 'tap-retry' });
  }
  /** The page went to the background or is going away: everything stops and waits for a tap. */
  pause(): void {
    this.#dispatch({ type: 'pause' });
  }
  talkDown(): void {
    this.#dispatch({ type: 'talk-down' });
  }
  talkUp(): void {
    this.#dispatch({ type: 'talk-up' });
  }

  /**
   * The learner sends a typed message (a contribution like a spoken one: it stops the tutor). Nothing is sent that the gateway
   * would refuse, and nothing when the connection is not up; the answer says which, so that the screen keeps the draft.
   */
  submitText(text: string, pasted: boolean): SubmitResult {
    const refused = textError(text);
    if (refused !== null) return refused;
    if (!typedEnabled(this.#state)) return 'not_connected';
    this.#sent = 'failed';
    this.#dispatch({ type: 'submit-text', text, pasted });
    return this.#sent;
  }

  /** The learner ends the lesson from the screen. */
  stop(): void {
    this.#dispatch({ type: 'press-stop' });
  }

  /** The learner picks a silence window; the choice goes to whoever holds it, and the gateway applies it from the next utterance. */
  chooseWindow(setting: WindowSetting): void {
    if (this.#windowChoice === null || !WINDOW_SETTINGS.includes(setting) || setting === this.#window) return;
    this.#window = setting;
    this.#windowChoice.choose(setting);
    this.#publish();
  }

  // --- the reducer and its effects --------------------------------------------------------------------------------------

  #dispatch(event: ScreenEvent): void {
    const [next, effects] = reduce(this.#state, event);
    this.#state = next; // before the effects: they may report back at once
    for (const effect of effects) this.#perform(effect);
    this.#publish();
  }

  #publish(): void {
    const next = viewOf(this.#state, this.#transcript, this.#window);
    if (sameView(next, this.#view)) return;
    this.#view = next;
    for (const listener of [...this.#listeners]) listener();
  }

  #perform(effect: Effect): void {
    switch (effect.kind) {
      case 'unlock-audio':
        this.#audio.unlock();
        break;
      case 'start-session':
        this.#startSession();
        break;
      case 'stop-session':
        this.#session?.stop();
        break;
      case 'open-mic':
        this.#openMic();
        break;
      case 'close-mic':
        this.#closeMic();
        break;
      case 'send-talk':
        this.#session?.sendTalkButton(effect.down);
        break;
      case 'send-text': {
        const result = this.#session?.sendText(effect.text, effect.pasted);
        this.#sent = result === undefined ? 'failed' : result.ok ? 'sent' : result.reason === 'not_open' ? 'not_connected' : result.reason;
        break;
      }
      case 'send-stop':
        this.#session?.sendStop();
        break;
      case 'play-chunk': {
        const samples = this.#reassembler.push(this.#chunk);
        this.#chunk = NO_CHUNK;
        if (samples.length > 0) this.#audio.enqueue(samples);
        break;
      }
      case 'drop-chunk':
        this.#reassembler.reset();
        this.#chunk = NO_CHUNK;
        break;
      case 'flush-playback':
        this.#audio.flush();
        this.#reassembler.reset();
        break;
    }
  }

  // --- the gateway --------------------------------------------------------------------------------------------------

  #startSession(): void {
    if (this.#session === null) this.#session = this.#createSession((event) => this.#onSession(event));
    if (this.#session === null) {
      this.#dispatch({ type: 'session', status: { name: 'gave_up' } }); // no gateway to connect to
      return;
    }
    this.#session.start();
  }

  #onSession(event: SessionEvent): void {
    switch (event.kind) {
      case 'status':
        this.#dispatch({ type: 'session', status: event.status });
        break;
      case 'state':
        if (event.state === 'speaking') this.#reassembler.reset(); // a new stream: half a sample of the last one is not part of it
        this.#dispatch({ type: 'gateway-state', state: event.state, at: this.#now() });
        break;
      case 'caption':
        this.#transcript = appendCaption(this.#transcript, event.caption);
        this.#publish();
        break;
      case 'audio':
        this.#chunk = event.bytes;
        this.#dispatch({ type: 'audio-chunk' });
        this.#chunk = NO_CHUNK;
        break;
    }
  }

  // --- the microphone -------------------------------------------------------------------------------------------------

  #openMic(): void {
    const token = ++this.#micToken;
    this.#detector.reset();
    void this.#audio
      .openMic(
        (frame) => this.#onFrame(frame),
        () => {
          if (token === this.#micToken) this.#dispatch({ type: 'microphone', status: 'lost' });
        },
      )
      .then((result) => {
        if (token !== this.#micToken) {
          if (result.ok) result.stop(); // the lesson left the live phases while the browser was asking
          return;
        }
        if (result.ok) this.#micStop = result.stop;
        else this.#dispatch({ type: 'microphone', status: result.error === 'denied' ? 'denied' : 'lost' });
      });
  }

  #closeMic(): void {
    this.#micToken += 1;
    this.#micStop?.();
    this.#micStop = null;
    this.#detector.reset();
    this.#emitLevel(0, true);
  }

  #onFrame(frame: Uint8Array<ArrayBuffer>): void {
    if (!micOpen(this.#state)) return; // a frame that was already on its way when the microphone closed
    const { voice, level } = this.#detector.push(bytesToPcm16(frame));
    this.#emitLevel(level, false);
    if (voice) this.#dispatch({ type: 'learner-voice', at: this.#now() });
    // while the tablet still plays the end of a sentence the microphone hears the tablet: silence goes in its place
    this.#session?.sendAudio(captureMuted(this.#state) ? new Uint8Array(frame.length) : frame);
  }

  #emitLevel(level: number, force: boolean): void {
    const at = this.#now();
    if (!force && at - this.#lastLevelAt < LEVEL_INTERVAL_MS) return;
    this.#lastLevelAt = at;
    for (const listener of this.#levelListeners) listener(level);
  }
}
