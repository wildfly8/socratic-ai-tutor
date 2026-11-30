import { format } from '../i18n/messages';
import { formatDay } from '../logic/progress';
import type { DatedWord } from '../api/types';
import { usePortal } from './context';
import { Heading, Link, Loading } from './shared';
import { useLoad } from './useLoad';

function Words({ title, words }: { title: string; words: DatedWord[] }) {
  const { t, locale } = usePortal();
  return (
    <section className="panel" aria-label={title}>
      <h2>
        {title} <span className="count">{format(t.count, { n: words.length })}</span>
      </h2>
      <ul className="words">
        {words.map((entry, index) => (
          <li key={`${entry.word}-${index}`}>
            <span className="word" lang="en">
              {entry.word}
            </span>
            <time dateTime={entry.day}>{formatDay(entry.day, locale)}</time>
          </li>
        ))}
      </ul>
    </section>
  );
}

/**
 * What the lessons recorded, and only that (specs/002-learner-progress FR-LRN-6, LRN-I4): words met, recalled on their own and mastered,
 * with their days, and the lessons and minutes. No score, no comparison, no streak, no word about how the child felt.
 */
export function ProgressScreen({ id }: { id: string }) {
  const { api, t, locale, fail } = usePortal();
  const { state, reload } = useLoad(() => api.progress(id, locale), [api, id, locale], fail);
  return (
    <section data-testid="progress-screen">
      <Heading>{t.progressTitle}</Heading>
      <Loading state={state} retry={reload}>
        {(report) => {
          const empty = report.met.length === 0 && report.recalled.length === 0 && report.mastered.length === 0 && report.lessons_completed === 0 && report.active_minutes === 0;
          return empty ? (
            <p data-testid="progress-nothing">{t.progressNothing}</p>
          ) : (
            <>
              <dl className="facts totals">
                <dt>{t.lessonsCompleted}</dt>
                <dd data-testid="lessons">{format(t.count, { n: report.lessons_completed })}</dd>
                <dt>{t.activeMinutes}</dt>
                <dd data-testid="minutes">{format(t.limitOption, { n: report.active_minutes })}</dd>
              </dl>
              <Words title={t.wordsMet} words={report.met} />
              <Words title={t.wordsRecalled} words={report.recalled} />
              <section className="panel" aria-label={t.wordsMastered}>
                <h2>
                  {t.wordsMastered} <span className="count">{format(t.count, { n: report.mastered.length })}</span>
                </h2>
                <ul className="words">
                  {report.mastered.map((word, index) => (
                    <li key={`${word}-${index}`}>
                      <span className="word" lang="en">
                        {word}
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
      <p>
        <Link to={{ name: 'child', id }}>{t.backToChild}</Link>
      </p>
    </section>
  );
}
