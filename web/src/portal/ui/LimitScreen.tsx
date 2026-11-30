import { useState } from 'react';
import { format } from '../i18n/messages';
import { limitChoices, nearestChoice } from '../logic/limit';
import { formatDay } from '../logic/progress';
import { usePortal } from './context';
import { Heading, Link, Loading, Result, okay, refused, type Outcome } from './shared';
import { useLoad } from './useLoad';

/** The daily time: what is set, what today is, and a choice that applies from the next day (specs/004-family FR-FAM-5). */
export function LimitScreen({ id }: { id: string }) {
  const { api, t, locale, me, fail } = usePortal();
  const { state, reload } = useLoad(() => api.child(id), [api, id], fail);
  const [chosen, setChosen] = useState<number | null>(null);
  const [outcome, setOutcome] = useState<Outcome | null>(null);
  const [busy, setBusy] = useState(false);
  const choices = limitChoices(me.options.limit_minutes);

  const save = (minutes: number): void => {
    setBusy(true);
    api.setLimit(id, minutes).then(
      (done) => {
        setBusy(false);
        setOutcome(okay('limitSaved', { date: formatDay(done.applies_from, locale) }));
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
        {(child) => {
          const selected = chosen ?? nearestChoice(child.limit.minutes, choices);
          return (
            <form
              className="form"
              onSubmit={(event) => {
                event.preventDefault();
                if (selected !== null) save(selected);
              }}
            >
              <p data-testid="limit-current">{format(t.limitCurrent, { n: child.limit.minutes })}</p>
              <p>{format(t.limitToday, { n: child.limit.today_minutes })}</p>
              <p>{format(t.limitRemaining, { n: child.limit.remaining_minutes })}</p>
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
                <p className="hint">{format(t.limitMinStart, { n: me.options.min_start_minutes })}</p>
              </div>
              <div className="actions">
                <button type="submit" className="btn primary" disabled={busy || selected === null || selected === child.limit.minutes} data-testid="save-limit">
                  {t.save}
                </button>
              </div>
            </form>
          );
        }}
      </Loading>
      <Result outcome={outcome} />
      <p>
        <Link to={{ name: 'child', id }}>{t.backToChild}</Link>
      </p>
    </section>
  );
}
