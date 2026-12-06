import { useEffect, useState } from 'react';
import type { Persona, PortalPorts, SignInKind, SignInOptions } from '../api/types';
import { t, type MessageKey } from '../i18n/messages';
import { messageKeyFor } from '../logic/errors';
import { Heading } from './shared';

const KINDS: readonly SignInKind[] = ['guardian', 'learner'];
const TITLE: Readonly<Record<SignInKind, MessageKey>> = { guardian: 'guardianSignInTitle', learner: 'learnerSignInTitle' };

function Personas({ kind, persona, busy, onChoose }: { kind: SignInKind; persona: Persona; busy: boolean; onChoose: (proof: string) => void }) {
  const titleId = `signin-${kind}`;
  return (
    <section className="panel" aria-labelledby={titleId} data-testid={`signin-${kind}`}>
      <h2 id={titleId}>{t[TITLE[kind]]}</h2>
      {persona.kind === 'development' ? (
        <>
          <p className="note">{t.signInDevelopmentNote}</p>
          <p id={`${titleId}-as`}>{t.signInAs}</p>
          <ul className="choices" aria-labelledby={`${titleId}-as`}>
            {persona.choices.map((choice) => (
              <li key={choice}>
                <button type="button" className="btn primary" disabled={busy} onClick={() => onChoose(choice)} data-testid={`persona-${kind}-${choice}`}>
                  {choice}
                </button>
              </li>
            ))}
          </ul>
        </>
      ) : (
        <p className="note">{t.signInUnavailable}</p>
      )}
    </section>
  );
}

/**
 * The sign-in. Who may sign in, and how, is the authenticators' (specs/004-family FAM-Q9, FAM-D35): the screen shows what the options say.
 * A guardian and a learner sign in by their own routes; a minor who has no sign-in of their own uses the code that their guardian made.
 */
export function SignIn({ api, onSignedIn, onCreate }: { api: PortalPorts; onSignedIn: () => void; onCreate: () => void }) {
  const [options, setOptions] = useState<SignInOptions | null>(null);
  const [problem, setProblem] = useState<MessageKey | null>(null);
  const [busy, setBusy] = useState(false);
  const [code, setCode] = useState('');

  useEffect(() => {
    let live = true;
    api.signInOptions().then(
      (found) => {
        if (live) setOptions(found);
      },
      (error: unknown) => {
        if (live) setProblem(messageKeyFor(error));
      },
    );
    return () => {
      live = false;
    };
  }, [api]);

  const attempt = (run: () => Promise<void>, refusedAs: MessageKey): void => {
    setBusy(true);
    setProblem(null);
    run().then(
      () => {
        setBusy(false);
        onSignedIn();
      },
      (error: unknown) => {
        setBusy(false);
        setProblem(messageKeyFor(error) === 'error_sign_in_failed' ? refusedAs : messageKeyFor(error));
      },
    );
  };

  return (
    <section className="signin" data-testid="signin">
      <Heading>{t.signInTitle}</Heading>
      <p>{t.signInIntro}</p>
      {options === null
        ? null
        : KINDS.map((kind) => <Personas key={kind} kind={kind} persona={options[kind]} busy={busy} onChoose={(proof) => attempt(() => api.signIn(kind, proof), 'signInFailed')} />)}
      <section className="panel" aria-labelledby="invitation-heading" data-testid="invitation">
        <h2 id="invitation-heading">{t.invitationTitle}</h2>
        <p>{t.invitationHelp}</p>
        <form
          className="form"
          onSubmit={(event) => {
            event.preventDefault();
            if (code.trim() !== '') attempt(() => api.redeemInvitation(code.trim()), 'invitationFailed');
          }}
        >
          <div className="field">
            <label htmlFor="invitation-code">{t.invitationLabel}</label>
            <input
              id="invitation-code"
              type="text"
              value={code}
              maxLength={32}
              autoComplete="off"
              autoCapitalize="off"
              spellCheck={false}
              data-testid="invitation-code"
              onChange={(event) => setCode(event.target.value)}
            />
          </div>
          <div className="actions">
            <button type="submit" className="btn" disabled={busy || code.trim() === ''} data-testid="use-invitation">
              {t.useInvitation}
            </button>
          </div>
        </form>
      </section>
      <p className="actions">
        <button type="button" className="btn primary" onClick={onCreate} data-testid="create-account">
          {t.createAccount}
        </button>
      </p>
      <div className="result-slot" aria-live="polite">
        {problem === null ? null : (
          <p className="bad" role="alert" data-testid="signin-problem">
            {t[problem]}
          </p>
        )}
      </div>
    </section>
  );
}
