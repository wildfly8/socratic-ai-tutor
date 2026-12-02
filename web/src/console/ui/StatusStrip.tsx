import { format } from '../i18n/messages';
import { clock, secondsSince } from '../logic/time';
import { canPause, canResume } from '../logic/commands';
import { useClass } from './context';
import { CommandButton } from './shared';

/** The always-visible strip: the class's status, the plan's step and its time, the time left, and pause and resume, the two commands that cannot wait. */
export function StatusStrip() {
  const { t, view, state, now } = useClass();
  const { status, phase, remaining_s: remaining, ended_reason: reason } = view.class;
  const running = status === 'Running' || status === 'Closing';
  const passed = running ? secondsSince(state.viewAt, now) : 0;
  const elapsed = phase === null ? 0 : phase.elapsed_s + passed;
  const left = remaining - passed; // `clock` shows nothing below zero
  return (
    <section className="strip" aria-labelledby="class-heading" data-testid="status-strip">
      <div className="strip-main">
        <h2 id="class-heading" className="strip-title">
          {t.classHeading}
          <span className="sep" aria-hidden="true" />
          <span data-testid="class-status">{t[`status_${status}`]}</span>
        </h2>
        {status === 'Ended' && reason !== null ? <p className="strip-line">{t[`endedReason_${reason}`]}</p> : null}
        {phase === null ? (
          <p className="strip-line" data-testid="phase-line">
            {t.noPhase}
          </p>
        ) : (
          <>
            <p className="strip-line" data-testid="phase-line">
              {format(t.phaseLine, { n: phase.index + 1, kind: t[`phaseKind_${phase.kind}`] })}
              <span className="sep" aria-hidden="true" />
              <span data-testid="phase-time">{format(t.phaseTime, { elapsed: clock(elapsed), budget: clock(phase.budget_s) })}</span>
            </p>
            <progress className="bar" aria-label={t.phaseProgress} max={Math.max(1, phase.budget_s)} value={Math.min(elapsed, Math.max(1, phase.budget_s))} />
          </>
        )}
        {running ? (
          <p className="strip-line strong" data-testid="remaining">
            {format(t.remaining, { time: clock(left) })}
          </p>
        ) : null}
      </div>
      <div className="strip-actions">
        <CommandButton label={t.cmd_pause} availability={canPause(view)} request={{ name: 'pause' }} tone="primary" testid="cmd-pause" whyVisible={false} />
        <CommandButton label={t.cmd_resume} availability={canResume(view)} request={{ name: 'resume' }} tone="primary" testid="cmd-resume" whyVisible={false} />
      </div>
    </section>
  );
}
