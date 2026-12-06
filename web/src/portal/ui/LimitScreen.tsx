import { useState } from 'react';
import type { Subject } from '../api/types';
import { format, t } from '../i18n/messages';
import { limitChoices, nearestChoice } from '../logic/limit';
import { formatDay } from '../logic/progress';
import { usePortal } from './context';
import { BackLink, Heading, Loading, Result, okay, refused, type Outcome } from './shared';
import { useLoad } from './useLoad';

/** The daily time: what is set, what today is, and a choice that applies from the next day (specs/004-family FR-FAM-5). */
export function LimitScreen({ subject }: { subject: Subject }) {
  const { api, me, fail } = usePortal();
  const { state, reload } = useLoad(() => api.account(subject), [api, subject.kind, subject.kind === 'learner' ? subject.id : ''], fail);
  const [chosen, setChosen] = useState<number | null>(null);
  const [outcome, setOutcome] = useState<Outcome | null>(null);
  const [busy, setBusy] = useState(false);
  const range = me.options.limit_minutes;
  const choices = range === null ? [] : limitChoices(range);

  const save = (minutes: number): void => {
    setBusy(true);
    api.setLimit(subject, minutes).then(
      (done) => {
        setBusy(false);
        setOutcome(okay('limitSaved', { date: formatDay(done.applies_from) }));
        reload();
      },
      (error: unknown) => {
        setBusy(false);
        fail(error);
        setOutcome(refused(error));
      },
    );
  };

  return (
    <section data-testid="limit-screen">
      <Heading>{t.limitTitle}</Heading>
      <Loading state={state} retry={reload}>
        {(learner) => {
          const selected = chosen ?? nearestChoice(learner.limit.minutes, choices);
          return (
            <form
              className="form"
              onSubmit={(event) => {
                event.preventDefault();
                if (selected !== null) save(selected);
              }}
            >
              <p data-testid="limit-current">{format(t.limitCurrent, { n: learner.limit.minutes })}</p>
              <p>{format(t.limitToday, { n: learner.limit.today_minutes })}</p>
              <p>{format(t.limitRemaining, { n: learner.limit.remaining_minutes })}</p>
              <div className="field">
                <label htmlFor="limit">{t.limitLabel}</label>
                <select id="limit" value={selected ?? ''} onChange={(event) => setChosen(Number(event.target.value))} data-testid="limit-select">
                  {choices.map((minutes) => (
                    <option key={minutes} value={minutes}>
                      {format(t.limitOption, { n: minutes })}
                    </option>
                  ))}
                </select>
                <p className="hint">{t.limitAppliesNote}</p>
                {range === null ? null : <p className="hint">{format(t.limitRangeNote, { min: range.min, max: range.max })}</p>}
                <p className="hint">{format(t.limitMinStart, { n: me.options.min_start_minutes })}</p>
              </div>
              <div className="actions">
                <button type="submit" className="btn primary" disabled={busy || selected === null || selected === learner.limit.minutes} data-testid="save-limit">
                  {t.save}
                </button>
              </div>
            </form>
          );
        }}
      </Loading>
      <Result outcome={outcome} />
      <BackLink subject={subject} />
    </section>
  );
}
