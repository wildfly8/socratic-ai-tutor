import { useEffect, useState } from 'react';
import type { PortalPorts, SignInOptions } from '../api/types';
import type { Catalog, MessageKey } from '../i18n/messages';
import { messageKeyFor } from '../logic/errors';
import { Heading } from './shared';

/** The sign-in. Who may sign in, and how, is the authenticator's (specs/004-family FAM-Q9): the screen shows what its options say. */
export function SignIn({ api, t, onSignedIn }: { api: PortalPorts; t: Catalog; onSignedIn: () => void }) {
  const [options, setOptions] = useState<SignInOptions | null>(null);
  const [problem, setProblem] = useState<MessageKey | null>(null);
  const [busy, setBusy] = useState(false);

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

  const signIn = (proof: string): void => {
    setBusy(true);
    setProblem(null);
    api.signIn(proof).then(
      () => {
        setBusy(false);
        onSignedIn();
      },
      (error: unknown) => {
        setBusy(false);
        setProblem(messageKeyFor(error) === 'error_sign_in_failed' ? 'signInFailed' : messageKeyFor(error));
      },
    );
  };

  return (
    <section className="signin" data-testid="signin">
      <Heading>{t.signInTitle}</Heading>
      <p>{t.signInIntro}</p>
      {options !== null && options.kind === 'development' ? (
        <>
          <p className="note">{t.signInDevelopmentNote}</p>
          <p id="signin-as">{t.signInAs}</p>
          <ul className="choices" aria-labelledby="signin-as">
            {options.choices.map((choice) => (
              <li key={choice}>
                <button type="button" className="btn primary" disabled={busy} onClick={() => signIn(choice)} data-testid={`persona-${choice}`}>
                  {choice}
                </button>
              </li>
            ))}
          </ul>
        </>
      ) : null}
      {options !== null && options.kind !== 'development' ? <p className="note">{t.signInUnavailable}</p> : null}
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
