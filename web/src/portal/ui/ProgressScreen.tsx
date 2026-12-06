import type { DatedConcept, Subject } from '../api/types';
import { format, t } from '../i18n/messages';
import { formatDay } from '../logic/progress';
import { usePortal } from './context';
import { BackLink, Heading, Loading } from './shared';
import { useLoad } from './useLoad';

function Concepts({ title, concepts }: { title: string; concepts: DatedConcept[] }) {
  return (
    <section className="panel" aria-label={title}>
      <h2>
        {title} <span className="count">{format(t.count, { n: concepts.length })}</span>
      </h2>
      <ul className="words">
        {concepts.map((entry, index) => (
          <li key={`${entry.concept}-${index}`}>
            <span className="word" lang="en">
              {entry.concept}
            </span>
            <time dateTime={entry.day}>{formatDay(entry.day)}</time>
          </li>
        ))}
      </ul>
    </section>
  );
}

/**
 * What the sessions recorded, and only that (specs/002-learner-progress FR-LRN-6, LRN-I4): concepts met, put into the learner's own words
 * and understood, with their days, and the sessions and minutes. No score, no comparison, no streak, no word about how the learner felt.
 * The same screen for a guardian (about a minor), an adult (about themself) and a minor (about themself).
 */
export function ProgressScreen({ subject }: { subject: Subject }) {
  const { api, fail } = usePortal();
  const { state, reload } = useLoad(() => api.progress(subject), [api, subject.kind, subject.kind === 'learner' ? subject.id : ''], fail);
  return (
    <section data-testid="progress-screen">
      <Heading>{t.progressTitle}</Heading>
      <Loading state={state} retry={reload}>
        {(report) => {
          const empty = report.met.length === 0 && report.articulated.length === 0 && report.understood.length === 0 && report.sessions_completed === 0 && report.active_minutes === 0;
          return empty ? (
            <p data-testid="progress-nothing">{t.progressNothing}</p>
          ) : (
            <>
              <dl className="facts totals">
                <dt>{t.sessionsCompleted}</dt>
                <dd data-testid="sessions">{format(t.count, { n: report.sessions_completed })}</dd>
                <dt>{t.activeMinutes}</dt>
                <dd data-testid="minutes">{format(t.limitOption, { n: report.active_minutes })}</dd>
              </dl>
              <Concepts title={t.conceptsMet} concepts={report.met} />
              <Concepts title={t.conceptsArticulated} concepts={report.articulated} />
              <section className="panel" aria-label={t.conceptsUnderstood}>
                <h2>
                  {t.conceptsUnderstood} <span className="count">{format(t.count, { n: report.understood.length })}</span>
                </h2>
                <ul className="words">
                  {report.understood.map((concept, index) => (
                    <li key={`${concept}-${index}`}>
                      <span className="word" lang="en">
                        {concept}
                      </span>
                    </li>
                  ))}
                </ul>
              </section>
              {report.complete ? null : <p className="note">{t.progressIncomplete}</p>}
              {report.text === null ? null : (
                <details className="panel">
                  <summary>{t.reportAsText}</summary>
                  <pre className="report-text" data-testid="report-text">
                    {report.text}
                  </pre>
                </details>
              )}
            </>
          );
        }}
      </Loading>
      <p className="hint">{t.progressFooter}</p>
      <BackLink subject={subject} />
    </section>
  );
}
