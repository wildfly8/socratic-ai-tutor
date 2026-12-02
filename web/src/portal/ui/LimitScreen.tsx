import { useState } from 'react';
import { format } from '../i18n/messages';
import { GROUP_SESSION } from '../logic/consent';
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
  const [chosenClass, setChosenClass] = useState<number | null>(null);
  const choices = limitChoices(me.options.limit_minutes);
  const classChoices = limitChoices(me.options.class_limit_minutes);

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

  const saveClass = (minutes: number): void => {
    setBusy(true);
    api.setClassLimit(id, minutes).then(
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
          const groupOn = child.consent.status === 'granted' && child.consent.scopes.includes(GROUP_SESSION);
          const selectedClass = chosenClass ?? nearestChoice(child.group.limit.minutes, classChoices);
          return (
            <>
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
            <section className="panel" aria-labelledby="group-limit-heading" data-testid="group-limit">
              <h2 id="group-limit-heading">{t.groupLimitTitle}</h2>
              {groupOn ? (
                <form
                  className="form"
                  onSubmit={(event) => {
                    event.preventDefault();
                    if (selectedClass !== null) saveClass(selectedClass);
                  }}
                >
                  <p data-testid="group-limit-current">{format(t.groupLimitCurrent, { n: child.group.limit.minutes })}</p>
                  <p>{format(t.groupLimitToday, { n: child.group.limit.today_minutes })}</p>
                  <p>{format(t.groupLimitRemaining, { n: child.group.limit.remaining_minutes })}</p>
                  <div className="field">
                    <label htmlFor="group-limit">{t.groupLimitLabel}</label>
                    <select id="group-limit" value={selectedClass ?? ''} onChange={(event) => setChosenClass(Number(event.target.value))} data-testid="group-limit-select">
                      {classChoices.map((minutes) => (
                        <option key={minutes} value={minutes}>
                          {format(t.limitOption, { n: minutes })}
                        </option>
                      ))}
                    </select>
                    <p className="hint">{t.limitAppliesNote}</p>
                    <p className="hint">{t.groupLimitSeparateNote}</p>
                    <p className="hint" data-testid="group-limit-proposal">{t.groupLimitProposalNote}</p>
                  </div>
                  <div className="actions">
                    <button type="submit" className="btn primary" disabled={busy || selectedClass === null || selectedClass === child.group.limit.minutes} data-testid="save-group-limit">
                      {t.save}
                    </button>
                  </div>
                </form>
              ) : (
                <p data-testid="group-limit-none">{t.groupLimitNone}</p>
              )}
            </section>
            </>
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
