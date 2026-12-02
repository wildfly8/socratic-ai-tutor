import { format } from '../i18n/messages';
import type { Alert } from '../api/types';
import { ackAlertRequest } from '../logic/commands';
import { answeredAlerts, openAlerts, severityOf } from '../logic/view';
import { pacificTime } from '../logic/time';
import { useClass } from './context';
import { CommandButton } from './shared';

/** The words of an alert: what happened, where, and (for a flag about a child the roster can name) about whom. Never what anyone said. */
export function useAlertWords() {
  const { t, locale, roomName } = useClass();
  return (alert: Alert): { title: string; hint: string; when: string; who: string | null; room: string } => {
    const room = alert.room === null ? roomName('main') : roomName(alert.room);
    return {
      title: format(t[`alert_${alert.kind}`], { room }),
      hint: t[`alertHint_${alert.kind}`],
      when: format(t.alertAt, { time: pacificTime(alert.at, locale), zone: t.pacificSuffix }),
      who: alert.kind === 'safety_hold' ? (alert.nickname === null ? t.alertUnknownSpeaker : format(t.alertAbout, { name: alert.nickname })) : null,
      room,
    };
  };
}

function AlertCard({ alert }: { alert: Alert }) {
  const { t, view } = useClass();
  const words = useAlertWords()(alert);
  // the alert of a breakout that has closed is acknowledged in the main room: the room it names is no longer there to answer
  const where = alert.room !== null && view.rooms.some((room) => room.id === alert.room) ? alert.room : null;
  const critical = severityOf(alert.kind) === 'critical';
  return (
    <li className={`alert ${critical ? 'critical' : 'notice'}`} data-testid={`alert-${alert.kind}`} data-alert-id={alert.id} data-severity={critical ? 'critical' : 'notice'}>
      <div className="alert-body">
        <h3 className="alert-title">{words.title}</h3>
        <p className="alert-hint">{words.hint}</p>
        <p className="alert-meta">
          <span>{words.when}</span>
          {words.who === null ? null : <span data-testid="alert-who">{words.who}</span>}
        </p>
      </div>
      <div className="alert-actions">
        <CommandButton
          label={t.cmd_ackAlert}
          name={format(t.label_ackAlert, { title: words.title })}
          availability={{ ok: true }}
          request={ackAlertRequest(alert.id, where)}
          tone={critical ? 'danger' : 'primary'}
          testid={`ack-${alert.id}`}
        />
      </div>
    </li>
  );
}

/** The alerts that need the teacher, the most urgent first, shown until the teacher acknowledges them. */
export function AlertsPanel() {
  const { t, view, state } = useClass();
  const open = openAlerts(view, state.acked);
  const done = answeredAlerts(view, state.acked);
  return (
    <section className="panel alerts" aria-labelledby="alerts-heading" data-testid="alerts">
      <h2 id="alerts-heading">{t.alertsTitle}</h2>
      {open.length === 0 ? (
        <p className="muted" data-testid="no-alerts">
          {t.noAlerts}
        </p>
      ) : (
        <ul className="alert-list">
          {open.map((alert) => (
            <AlertCard key={alert.id} alert={alert} />
          ))}
        </ul>
      )}
      {open.length > 0 ? <p className="hint">{t.alertAckNote}</p> : null}
      {done.length === 0 ? null : (
        <details className="answered">
          <summary>{t.alertsAnswered}</summary>
          <ul className="answered-list">
            {done.map((alert) => (
              <AnsweredRow key={alert.id} alert={alert} />
            ))}
          </ul>
        </details>
      )}
    </section>
  );
}

function AnsweredRow({ alert }: { alert: Alert }) {
  const words = useAlertWords()(alert);
  return (
    <li data-testid="answered-alert">
      {words.title} <span className="muted">{words.when}</span>
    </li>
  );
}
