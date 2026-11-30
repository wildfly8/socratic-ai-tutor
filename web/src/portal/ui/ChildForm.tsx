import { useState, type FormEvent } from 'react';
import type { Child, ProfilePatch } from '../api/types';
import { format } from '../i18n/messages';
import { interestLabel } from '../logic/interests';
import { usePortal } from './context';
import { LegalBlock, Result, okay, refused, type Outcome } from './shared';

type Props = { mode: 'create' } | { mode: 'edit'; child: Child; onSaved: (child: Child) => void; onCancel: () => void };

const same = (a: readonly string[], b: readonly string[]): boolean => a.length === b.length && a.every((item) => b.includes(item));

/** The child's profile: a nickname, an age band and interests from the server's list, and nothing else (specs/004-family FR-FAM-1). */
export function ChildForm(props: Props) {
  const { api, t, me, go, fail } = usePortal();
  const current = props.mode === 'edit' ? props.child.profile : null;
  const [nickname, setNickname] = useState(current?.nickname ?? '');
  const [ageBand, setAgeBand] = useState<number | null>(current?.age_band ?? null);
  const [interests, setInterests] = useState<string[]>(current?.interests ?? []);
  const [outcome, setOutcome] = useState<Outcome | null>(null);
  const [busy, setBusy] = useState(false);

  const patch: ProfilePatch = {};
  if (current !== null) {
    if (nickname.trim() !== current.nickname) patch.nickname = nickname;
    if (ageBand !== null && ageBand !== current.age_band) patch.age_band = ageBand;
    if (!same(interests, current.interests)) patch.interests = interests;
  }
  const ready = nickname.trim() !== '' && ageBand !== null && (props.mode === 'create' || Object.keys(patch).length > 0);

  const toggle = (interest: string, on: boolean): void =>
    setInterests((now) => (on ? [...now.filter((item) => item !== interest), interest] : now.filter((item) => item !== interest)));

  const submit = (event: FormEvent): void => {
    event.preventDefault();
    if (!ready || ageBand === null) return;
    setBusy(true);
    const sent = props.mode === 'create' ? api.createChild({ nickname, age_band: ageBand, interests }) : api.updateChild(props.child.child_id, patch);
    sent.then(
      (child) => {
        setBusy(false);
        if (props.mode === 'create') go({ name: 'child', id: child.child_id });
        else {
          setOutcome(okay('profileSaved'));
          props.onSaved(child);
        }
      },
      (error: unknown) => {
        setBusy(false);
        fail(error);
        setOutcome(refused(error));
      },
    );
  };

  const nicknameBad = outcome !== null && outcome.kind === 'error' && outcome.key === 'state_nickname_invalid';
  return (
    <form className="form" onSubmit={submit} data-testid="child-form" noValidate>
      <div className="field">
        <label htmlFor="nickname">{t.nicknameLabel}</label>
        <input
          id="nickname"
          name="nickname"
          type="text"
          value={nickname}
          maxLength={40}
          autoComplete="off"
          autoCapitalize="off"
          spellCheck={false}
          aria-describedby="nickname-hint"
          aria-invalid={nicknameBad ? 'true' : 'false'}
          onChange={(event) => setNickname(event.target.value)}
        />
        <p id="nickname-hint" className="hint">
          {t.nicknameHint}
        </p>
      </div>
      <fieldset className="field">
        <legend>{t.ageLabel}</legend>
        <div className="options">
          {me.options.age_bands.map((band) => (
            <label key={band} className="option">
              <input type="radio" name="age" value={band} checked={ageBand === band} onChange={() => setAgeBand(band)} />
              <span>{format(t.childAge, { n: band })}</span>
            </label>
          ))}
        </div>
      </fieldset>
      <fieldset className="field">
        <legend>{t.interestsLabel}</legend>
        <div className="options">
          {me.options.interests.map((interest) => (
            <label key={interest} className="option">
              <input type="checkbox" name="interest" value={interest} checked={interests.includes(interest)} onChange={(event) => toggle(interest, event.target.checked)} />
              <span>{interestLabel(t, interest)}</span>
            </label>
          ))}
        </div>
      </fieldset>
      {props.mode === 'create' ? <LegalBlock id="data_minimisation" headingLevel={3} /> : null}
      <div className="actions">
        <button type="submit" className="btn primary" disabled={!ready || busy} data-testid="save-child">
          {props.mode === 'create' ? t.createChild : t.save}
        </button>
        {props.mode === 'edit' ? (
          <button type="button" className="btn" onClick={props.onCancel}>
            {t.cancel}
          </button>
        ) : null}
      </div>
      <Result outcome={outcome} />
    </form>
  );
}

/** The screen for a new child. */
export function NewChild() {
  const { t } = usePortal();
  return (
    <section data-testid="new-child">
      <h1 className="title" tabIndex={-1}>
        {t.newChildTitle}
      </h1>
      <ChildForm mode="create" />
    </section>
  );
}
