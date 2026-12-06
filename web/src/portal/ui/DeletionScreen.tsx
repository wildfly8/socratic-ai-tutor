import { useState } from 'react';
import type { DeletionChallenge, Subject } from '../api/types';
import { format, t } from '../i18n/messages';
import { typedMatches } from '../logic/deletion';
import { messageKeyFor } from '../logic/errors';
import { usePortal } from './context';
import { BackLink, Heading, LegalBlock, Link, Loading, Result, okay, refused, type Outcome } from './shared';
import { useLoad } from './useLoad';

/** Deletion in two steps: ask, then type the nickname to confirm. The gate closes at the second step and every context purges within days (FR-FAM-7). */
export function DeletionScreen({ subject }: { subject: Subject }) {
  const { api, me, fail } = usePortal();
  const { state, reload } = useLoad(() => api.account(subject), [api, subject.kind, subject.kind === 'learner' ? subject.id : ''], fail);
  const [challenge, setChallenge] = useState<DeletionChallenge | null>(null);
  const [typed, setTyped] = useState('');
  const [outcome, setOutcome] = useState<Outcome | null>(null);
  const [requested, setRequested] = useState(false);
  const [busy, setBusy] = useState(false);

  const ask = (): void => {
    setBusy(true);
    setOutcome(null);
    api.requestDeletion(subject).then(
      (made) => {
        setBusy(false);
        setChallenge(made);
      },
      (error: unknown) => {
        setBusy(false);
        fail(error);
        setOutcome(refused(error));
      },
    );
  };

  const confirm = (made: DeletionChallenge): void => {
    setBusy(true);
    api.confirmDeletion(subject, made.challenge, typed).then(
      (done) => {
        setBusy(false);
        setChallenge(null);
        setRequested(true);
        setOutcome(okay('deletionRequested', { days: done.purge_within_days }));
        reload();
      },
      (error: unknown) => {
        setBusy(false);
        fail(error);
        if (messageKeyFor(error) === 'state_confirmation_expired') setChallenge(null); // the step starts again
        setOutcome(refused(error));
      },
    );
  };

  return (
    <section data-testid="deletion-screen">
      <Heading>{t.deletionTitle}</Heading>
      <Loading state={state} retry={reload}>
        {(learner) =>
          learner.consent.status === 'deleted' || requested ? (
            <p className="note" data-testid="deletion-pending">
              {format(t.deletionPending, { days: me.options.purge_days })}
            </p>
          ) : (
            <>
              <LegalBlock id="deletion_info" />
              <p className="note">{t.deletionNoUndo}</p>
              {challenge === null ? (
                <button type="button" className="btn danger" disabled={busy} onClick={ask} data-testid="request-deletion">
                  {t.requestDeletion}
                </button>
              ) : (
                <form
                  className="form"
                  data-testid="deletion-form"
                  onSubmit={(event) => {
                    event.preventDefault();
                    if (learner.profile !== null && typedMatches(typed, learner.profile.nickname)) confirm(challenge);
                  }}
                >
                  <p id="deletion-prompt">{format(t.deletionTypePrompt, { name: learner.profile === null ? '' : learner.profile.nickname })}</p>
                  <div className="field">
                    <label htmlFor="typed">{t.typedLabel}</label>
                    <input id="typed" type="text" value={typed} autoComplete="off" autoCapitalize="off" spellCheck={false} aria-describedby="deletion-prompt" data-testid="typed" onChange={(event) => setTyped(event.target.value)} />
                  </div>
                  <div className="actions">
                    <button type="submit" className="btn danger" disabled={busy || learner.profile === null || !typedMatches(typed, learner.profile.nickname)} data-testid="confirm-deletion">
                      {t.confirmDeletion}
                    </button>
                    <button type="button" className="btn" onClick={() => setChallenge(null)}>
                      {t.cancel}
                    </button>
                  </div>
                </form>
              )}
            </>
          )
        }
      </Loading>
      <Result outcome={outcome} />
      {requested ? (
        <p>
          <Link to={{ name: 'home' }}>{t.backToHome}</Link>
        </p>
      ) : (
        <BackLink subject={subject} />
      )}
    </section>
  );
}
