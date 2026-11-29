/**
 * The talk screen's shell: it joins the gateway session, the browser's audio and the pure reducer (`state.ts`), performs
 * the reducer's effects in order, and gives React a small stable view to read. Everything the child's tablet does with the
 * microphone and the speaker is decided in the reducer; this class only does it.
 *
 * Nothing here keeps audio or words: a frame goes from the microphone to the socket and is dropped, the tutor's chunk
 * goes from the socket to the player and is dropped, and no log line is written.
 */

import type { AudioPorts } from '../audio/webaudio';
import { VoiceDetector, type VoiceConfig, DEFAULT_VOICE } from '../audio/voice';
import type { GatewaySession, SessionEvent } from '../client/session';
import { PcmReassembler, bytesToPcm16 } from '../protocol/audio';
import { INITIAL, captureMuted, micOpen, phaseOf, reduce, talkEnabled, type Effect, type Phase, type ScreenEvent, type ScreenState } from './state';

export interface ControllerDeps {
  readonly audio: AudioPorts;
  /** Builds the gateway session, or says there is no gateway to connect to (a page that is not served by one). */
  readonly createSession: (onEvent: (event: SessionEvent) => void) => GatewaySession | null;
  readonly now: () => number;
  readonly voice?: VoiceConfig;
}

export interface ScreenView {
  readonly phase: Phase;
  readonly micOpen: boolean;
  readonly talkEnabled: boolean;
  readonly talkHeld: boolean;
  readonly picture: string | null;
  readonly retry: ScreenState['retry'];
}

const LEVEL_INTERVAL_MS = 50;
const NO_CHUNK = new Uint8Array(0);

function viewOf(state: ScreenState): ScreenView {
  return { phase: phaseOf(state), micOpen: micOpen(state), talkEnabled: talkEnabled(state), talkHeld: state.talkHeld, picture: state.picture, retry: state.retry };
}

function sameView(a: ScreenView, b: ScreenView): boolean {
  return (
    a.phase === b.phase && a.micOpen === b.micOpen && a.talkEnabled === b.talkEnabled && a.talkHeld === b.talkHeld && a.picture === b.picture &&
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
  #state: ScreenState = INITIAL;
  #view: ScreenView = viewOf(INITIAL);
  #session: GatewaySession | null = null;
  #chunk: Uint8Array = NO_CHUNK;
  #micToken = 0;
  #micStop: (() => void) | null = null;
  #lastLevelAt = Number.NEGATIVE_INFINITY;

  constructor(deps: ControllerDeps) {
    this.#audio = deps.audio;
    this.#createSession = deps.createSession;
    this.#now = deps.now;
    this.#detector = new VoiceDetector(deps.voice ?? DEFAULT_VOICE);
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

  // --- what the child and the page do ------------------------------------------------------------------------------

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

  // --- the reducer and its effects --------------------------------------------------------------------------------------

  #dispatch(event: ScreenEvent): void {
    const [next, effects] = reduce(this.#state, event);
    this.#state = next; // before the effects: they may report back at once
    for (const effect of effects) this.#perform(effect);
    this.#publish();
  }

  #publish(): void {
    const next = viewOf(this.#state);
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
      this.#dispatch({ type: 'session', status: { name: 'gave_up' } }); // no gateway to connect to: ask a grown-up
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
      case 'display':
        this.#dispatch({ type: 'display', asset: event.pictureAssetId });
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
    if (voice) this.#dispatch({ type: 'child-voice', at: this.#now() });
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
