import { useSyncExternalStore } from 'react';
import type { Catalog, MessageKey } from '../i18n/messages';
import type { ScreenView } from '../screen/controller';
import type { Phase } from '../screen/state';
import { Character } from './Character';
import { PlayIcon, RetryIcon, SleepIcon, TabletsIcon, WifiOffIcon, MicIcon } from './icons';
import { MicIndicator } from './MicIndicator';
import { PictureCard } from './PictureCard';
import { TalkButton } from './TalkButton';

/** What the screen needs of its controller; `TalkController` is one, and the component tests use a smaller one. */
export interface ScreenPorts {
  subscribe(listener: () => void): () => void;
  getView(): ScreenView;
  subscribeLevel(listener: (level: number) => void): () => void;
  start(): void;
  retry(): void;
  talkDown(): void;
  talkUp(): void;
}

const STATUS: Readonly<Record<Phase, MessageKey>> = {
  idle: 'statusIdle',
  connecting: 'statusConnecting',
  listening: 'statusListening',
  thinking: 'statusThinking',
  speaking: 'statusSpeaking',
  offline: 'offline',
  blocked: 'blocked',
  fenced: 'fenced',
  ended: 'ended',
};

/** The phases in which a grown-up must read something: the child's screen needs no words. */
const NOTICE: ReadonlySet<Phase> = new Set<Phase>(['offline', 'blocked', 'fenced', 'ended']);

function noticeKey(view: ScreenView): MessageKey {
  if (view.phase === 'offline' && view.retry?.gaveUp) return 'offlineGaveUp';
  return STATUS[view.phase];
}

function NoticeIcon({ phase }: { phase: Phase }) {
  if (phase === 'fenced') return <TabletsIcon />;
  if (phase === 'blocked') return <MicIcon slashed />;
  if (phase === 'ended') return <SleepIcon />;
  return <WifiOffIcon />;
}

export function TalkScreen({ controller, catalog }: { controller: ScreenPorts; catalog: Catalog }) {
  const view = useSyncExternalStore(controller.subscribe, controller.getView);
  const { phase } = view;
  const canRetry = phase === 'blocked' || (phase === 'offline' && view.retry?.gaveUp === true);
  return (
    <main className="screen" data-phase={phase} data-picture={view.picture !== null}>
      <header className="top">
        <MicIndicator open={view.micOpen} subscribeLevel={controller.subscribeLevel} catalog={catalog} />
      </header>

      <section className="stage">
        <Character phase={phase} />
        {view.picture !== null ? <PictureCard assetId={view.picture} label={catalog.pictureCard} /> : null}
      </section>

      {NOTICE.has(phase) ? (
        <div className="notice" data-testid="notice" role="status" aria-live="polite">
          <NoticeIcon phase={phase} />
          <p>{catalog[noticeKey(view)]}</p>
        </div>
      ) : (
        <p className="status" data-testid="status" role="status" aria-live="polite">
          {catalog[STATUS[phase]]}
        </p>
      )}

      <footer className="controls">
        {phase === 'idle' ? (
          <button type="button" className="start" data-testid="start" aria-label={catalog.start} onClick={() => controller.start()}>
            <PlayIcon />
          </button>
        ) : null}
        {view.talkEnabled ? (
          <TalkButton held={view.talkHeld} enabled catalog={catalog} onDown={() => controller.talkDown()} onUp={() => controller.talkUp()} />
        ) : null}
        {canRetry ? (
          <button type="button" className="retry" data-testid="retry" aria-label={catalog.retry} onClick={() => controller.retry()}>
            <RetryIcon />
          </button>
        ) : null}
      </footer>
    </main>
  );
}
