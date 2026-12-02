import { useEffect, useMemo } from 'react';
import type { ConsolePorts, Room } from '../api/types';
import { format, type Catalog, type Locale } from '../i18n/messages';
import { targetOf, type NewKey } from '../logic/commands';
import type { Clock, Fatal } from '../logic/stream';
import { facilitatorAlive, openAlerts } from '../logic/view';
import { secondsSince } from '../logic/time';
import { Announcer, Result } from './Announcer';
import { AlertsPanel } from './Alerts';
import { CommandsPanel } from './Commands';
import { ClassCtx, type ClassContext } from './context';
import { RoomsPanel } from './Rooms';
import { RosterPanel } from './Roster';
import { StatusStrip } from './StatusStrip';
import { useClassConsole, useNow } from './useClassConsole';

interface Props {
  api: ConsolePorts;
  classId: string;
  t: Catalog;
  locale: Locale;
  clock: Clock;
  newKey: NewKey;
  onFatal: (why: Fatal) => void;
  onNeed: (title: string | null) => void; // the most urgent alert that waits for the teacher, in words, for the title of the page
}

function Banners({ ctx }: { ctx: ClassContext }) {
  const { t, state, view, now } = ctx;
  const lost = !facilitatorAlive(view, secondsSince(state.viewAt, now));
  return (
    <div className="banners">
      {state.stream === 'lost' ? (
        <p className="banner bad" data-testid="connection-lost">
          {format(t.connLost, { n: state.attempts })}
        </p>
      ) : null}
      {state.unreadable > 0 ? (
        <p className="banner warn" data-testid="unreadable">
          {t.connUnreadable}
        </p>
      ) : null}
      {state.heartbeatFailing ? (
        <p className="banner warn" data-testid="ack-failing">
          {t.ackFailing}
        </p>
      ) : null}
      {lost ? (
        <div className="banner bad lost" data-testid="facilitator-lost">
          <strong>{t.facilitatorLostTitle}</strong>
          <span>{t.facilitatorLostBody}</span>
        </div>
      ) : null}
    </div>
  );
}

/** One class's screen: the stream and its state in, the panels out. */
export function ClassScreen({ api, classId, t, locale, clock, newKey, onFatal, onNeed }: Props) {
  const { state, view, send } = useClassConsole(api, classId, clock, newKey, onFatal);
  const now = useNow(clock);
  const roomName = useMemo(
    () =>
      (room: Room | string): string => {
        const id = typeof room === 'string' ? room : room.id;
        const kind = typeof room === 'string' ? (room === 'main' ? 'main' : 'breakout') : room.kind;
        return kind === 'main' ? t.roomMain : format(t.roomBreakout, { id });
      },
    [t],
  );
  const context = useMemo<ClassContext | null>(
    () =>
      view === null
        ? null
        : {
            t,
            locale,
            view,
            state,
            now,
            send,
            busy: (request) => state.pending.has(targetOf(request)),
            roomName,
          },
    [t, locale, view, state, now, send, roomName],
  );

  const top = view === null ? undefined : openAlerts(view, state.acked)[0];
  const need = top === undefined ? null : format(t[`alert_${top.kind}`], { room: roomName(top.room ?? 'main') });
  useEffect(() => {
    onNeed(need);
    return () => onNeed(null);
  }, [need, onNeed]);

  return (
    <div className="class-screen" data-testid="class-screen" data-stream={state.stream}>
      <h1 className="sr-only">{format(t.classLabel, { id: classId })}</h1>
      <Announcer t={t} outcome={state.outcome} announcement={state.announcement} />
      {context === null ? (
        <p className="loading" role="status" data-testid="waiting-view">
          {state.stream === 'lost' ? format(t.connLost, { n: state.attempts }) : state.unreadable > 0 ? t.connUnreadable : t.waitingForView}
        </p>
      ) : (
        <ClassCtx.Provider value={context}>
          <div className="top-block">
            <StatusStrip />
            <Banners ctx={context} />
            <AlertsPanel />
          </div>
          <Result t={t} outcome={state.outcome} />
          <div className="columns">
            <div className="col">
              <RoomsPanel />
              <CommandsPanel />
            </div>
            <div className="col">
              <RosterPanel />
            </div>
          </div>
        </ClassCtx.Provider>
      )}
    </div>
  );
}
