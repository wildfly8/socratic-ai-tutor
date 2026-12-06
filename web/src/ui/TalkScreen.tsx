import { useState, useSyncExternalStore } from 'react';
import type { Catalog, MessageKey } from '../i18n/messages';
import type { ScreenView, SubmitResult, WindowSetting } from '../screen/controller';
import type { Activity, Phase } from '../screen/state';
import { MicIndicator } from './MicIndicator';
import { SocratesMark } from './SocratesMark';
import { TalkButton } from './TalkButton';
import { Transcript } from './Transcript';
import { EMPTY_DRAFT, TypedInput, type Draft } from './TypedInput';
import { WindowSelector } from './WindowSelector';

/** What the screen needs of its controller; `TalkController` is one, and the component tests use a smaller one. */
export interface ScreenPorts {
  subscribe(listener: () => void): () => void;
  getView(): ScreenView;
  subscribeLevel(listener: (level: number) => void): () => void;
  start(): void;
  retry(): void;
  talkDown(): void;
  talkUp(): void;
  submitText(text: string, pasted: boolean): SubmitResult;
  stop(): void;
  chooseWindow(setting: WindowSetting): void;
}

const ACTIVITY: Readonly<Record<Activity, MessageKey>> = {
  listening: 'statusListening',
  thinking: 'statusThinking',
  speaking: 'statusSpeaking',
};

/** The phases in which the screen says something that the learner must read, apart from the state. */
const NOTICE: Readonly<Partial<Record<Phase, MessageKey>>> = {
  offline: 'offline',
  blocked: 'blocked',
  fenced: 'fenced',
  ended: 'ended',
};

/** The state in words, or null where the notice says it all. */
function statusKey(view: ScreenView): MessageKey | null {
  if (view.stopping) return 'stopping';
  switch (view.phase) {
    case 'idle':
      return 'statusIdle';
    case 'connecting':
      return 'statusConnecting';
    case 'listening':
    case 'thinking':
    case 'speaking':
      return ACTIVITY[view.phase];
    case 'blocked':
      return view.activity === 'thinking' || view.activity === 'speaking' ? ACTIVITY[view.activity] : null; // nobody listens for a voice here
    default:
      return null;
  }
}

function noticeKey(view: ScreenView): MessageKey | null {
  if (view.phase === 'offline' && view.retry?.gaveUp) return 'offlineGaveUp';
  return NOTICE[view.phase] ?? null;
}

/** The phases in which the typed field is part of the page: after the start and before the end. */
const TYPING: ReadonlySet<Phase> = new Set<Phase>(['connecting', 'listening', 'thinking', 'speaking', 'offline', 'blocked']);

export function TalkScreen({ controller, catalog }: { controller: ScreenPorts; catalog: Catalog }) {
  const view = useSyncExternalStore(controller.subscribe, controller.getView);
  const [draft, setDraft] = useState<Draft>(EMPTY_DRAFT);
  const [problem, setProblem] = useState<'too_long' | 'not_sent' | null>(null);
  const [transcriptShown, setTranscriptShown] = useState(false);
  const { phase } = view;
  const status = statusKey(view);
  const notice = noticeKey(view);
  const canRetry = phase === 'blocked' || (phase === 'offline' && view.retry?.gaveUp === true);

  const submit = (): void => {
    const result = controller.submitText(draft.text, draft.pasted);
    if (result === 'sent') {
      setDraft(EMPTY_DRAFT);
      setProblem(null);
    } else if (result !== 'blank_text') {
      setProblem(result === 'text_too_long' ? 'too_long' : 'not_sent'); // the draft stays: nothing the learner wrote is lost
    }
  };

  return (
    <main className="screen" data-phase={phase} data-activity={view.activity ?? ''}>
      <header className="top">
        <h1>
          <SocratesMark />
          {catalog.appName}
        </h1>
        <MicIndicator open={view.micOpen} subscribeLevel={controller.subscribeLevel} catalog={catalog} />
      </header>

      <div className="status-row">
        {status === null ? null : (
          <p className="status" data-testid="status" role="status" aria-live="polite">
            <span className="dot" aria-hidden="true" />
            <span>{catalog[status]}</span>
          </p>
        )}
        {phase === 'idle' && view.transcript.length === 0 ? null : (
          <button
            type="button"
            className="toggle"
            data-testid="transcript-toggle"
            aria-expanded={transcriptShown}
            aria-controls="transcript"
            onClick={() => setTranscriptShown((shown) => !shown)}
          >
            {catalog.transcript}
          </button>
        )}
      </div>

      {phase === 'idle' && view.transcript.length === 0 ? (
        <section className="hero" aria-labelledby="welcome-title">
          <div className="hero-mark">
            <SocratesMark />
          </div>
          <h2 id="welcome-title">{catalog.welcomeTitle}</h2>
          <p className="lead">{catalog.welcomeBody}</p>
          <ul className="hints">
            <li>{catalog.hintTalk}</li>
            <li>{catalog.hintType}</li>
            <li>{catalog.hintStop}</li>
          </ul>
          <p className="quote">
            {catalog.quote} <span>{catalog.quoteSource}</span>
          </p>
        </section>
      ) : null}

      {notice === null ? null : (
        <div className="notice" data-testid="notice" role="status" aria-live="polite">
          <p>{catalog[notice]}</p>
        </div>
      )}

      {transcriptShown ? (
        <Transcript entries={view.transcript} catalog={catalog} />
      ) : phase === 'idle' && view.transcript.length === 0 ? (
        <div className="spacer" />
      ) : (
        <div className="presence" data-activity={view.activity ?? ''}>
          <div className="presence-mark">
            <SocratesMark />
          </div>
        </div>
      )}

      {view.windowChoice === null ? null : (
        <WindowSelector current={view.windowChoice.current} onChoose={(setting) => controller.chooseWindow(setting)} catalog={catalog} />
      )}

      {TYPING.has(phase) ? (
        <TypedInput
          draft={draft}
          onDraft={(next) => {
            setDraft(next);
            setProblem(null);
          }}
          enabled={view.typedEnabled}
          problem={problem}
          onSubmit={submit}
          catalog={catalog}
        />
      ) : null}

      <footer className="controls">
        {phase === 'idle' ? (
          <button type="button" className="primary" data-testid="start" onClick={() => controller.start()}>
            {catalog.start}
          </button>
        ) : null}
        {view.talkEnabled ? (
          <>
            <TalkButton held={view.talkHeld} enabled catalog={catalog} onDown={() => controller.talkDown()} onUp={() => controller.talkUp()} />
            <p id="talk-help" className="help">{catalog.talkHelp}</p>
          </>
        ) : null}
        {canRetry ? (
          <button type="button" className="primary" data-testid="retry" onClick={() => controller.retry()}>
            {phase === 'blocked' ? catalog.retryMic : catalog.retry}
          </button>
        ) : null}
        {view.typedEnabled ? (
          <button type="button" className="stop" data-testid="stop" disabled={!view.stopEnabled} onClick={() => controller.stop()}>
            {catalog.stop}
          </button>
        ) : null}
      </footer>
    </main>
  );
}
