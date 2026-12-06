import { useEffect, useState, type FormEvent } from 'react';
import type { Learner, LearnerPatch, OwnPatch, Subject } from '../api/types';
import { t } from '../i18n/messages';
import { CHANNELS, newMinorBody } from '../logic/declaration';
import { usePortal } from './context';
import { LegalBlock, Result, okay, refused, type Outcome } from './shared';

const CHANNEL_TEXT = { email: 'channelEmail', sms: 'channelSms' } as const;

/** The edit of a profile: the nickname and the time zone, and for an adult their own contact. The band and the country are fixed (FAM-D36). */
export function ProfileEdit({ subject, learner, onSaved, onCancel }: { subject: Subject; learner: Learner; onSaved: () => void; onCancel: () => void }) {
  const { api, fail } = usePortal();
  const profile = learner.profile;
  const [nickname, setNickname] = useState(profile?.nickname ?? '');
  const [zone, setZone] = useState(profile?.time_zone ?? '');
  const [channel, setChannel] = useState(profile?.contact?.channel ?? '');
  const [address, setAddress] = useState(profile?.contact?.address ?? '');
  const [outcome, setOutcome] = useState<Outcome | null>(null);
  const [busy, setBusy] = useState(false);
  const own = subject.kind === 'self';

  const patch: OwnPatch = {};
  if (profile !== null) {
    if (nickname.trim() !== profile.nickname) patch.nickname = nickname;
    if (zone.trim() !== '' && zone.trim() !== profile.time_zone) patch.time_zone = zone.trim();
    if (own && (channel !== (profile.contact?.channel ?? '') || address.trim() !== (profile.contact?.address ?? '')) && channel !== '' && address.trim() !== '') {
      patch.channel = channel;
      patch.contact = address.trim();
    }
  }
  const ready = nickname.trim() !== '' && Object.keys(patch).length > 0;

  const submit = (event: FormEvent): void => {
    event.preventDefault();
    if (!ready) return;
    setBusy(true);
    const sent = subject.kind === 'self' ? api.updateOwn(patch) : api.updateLearner(subject.id, patch as LearnerPatch);
    sent.then(
      () => {
        setBusy(false);
        setOutcome(okay('profileSaved'));
        onSaved();
      },
      (error: unknown) => {
        setBusy(false);
        fail(error);
        setOutcome(refused(error));
      },
    );
  };

  return (
    <form className="form" onSubmit={submit} data-testid="profile-form" noValidate>
      <div className="field">
        <label htmlFor="nickname">{t.nicknameLabel}</label>
        <input id="nickname" type="text" value={nickname} maxLength={40} autoComplete="off" spellCheck={false} aria-describedby="nickname-hint" onChange={(event) => setNickname(event.target.value)} />
        <p id="nickname-hint" className="hint">
          {t.nicknameHint}
        </p>
      </div>
      <div className="field">
        <label htmlFor="zone">{t.timeZoneLabel}</label>
        <input id="zone" type="text" value={zone} maxLength={64} autoComplete="off" spellCheck={false} aria-describedby="zone-hint" onChange={(event) => setZone(event.target.value)} />
        <p id="zone-hint" className="hint">
          {t.timeZoneHint}
        </p>
      </div>
      {own ? (
        <>
          <div className="field">
            <label htmlFor="channel">{t.contactChannelLabel}</label>
            <select id="channel" value={channel} onChange={(event) => setChannel(event.target.value)}>
              <option value="">{t.choose}</option>
              {CHANNELS.map((item) => (
                <option key={item} value={item}>
                  {t[CHANNEL_TEXT[item]]}
                </option>
              ))}
            </select>
          </div>
          <div className="field">
            <label htmlFor="address">{t.contactAddressLabel}</label>
            <input id="address" type="text" value={address} maxLength={254} autoComplete="off" spellCheck={false} onChange={(event) => setAddress(event.target.value)} />
          </div>
        </>
      ) : null}
      <div className="actions">
        <button type="submit" className="btn primary" disabled={!ready || busy} data-testid="save-profile">
          {t.save}
        </button>
        <button type="button" className="btn" onClick={onCancel}>
          {t.cancel}
        </button>
      </div>
      <Result outcome={outcome} />
    </form>
  );
}

/** The screen for a new learner: a guardian adds another minor, with the same declaration as at sign-up. */
export function NewLearner() {
  const { api, go, fail } = usePortal();
  const [nickname, setNickname] = useState('');
  const [jurisdiction, setJurisdiction] = useState('');
  const [zone, setZone] = useState('');
  const [countries, setCountries] = useState<string[]>([]);
  const [outcome, setOutcome] = useState<Outcome | null>(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    let live = true;
    api.signInOptions().then(
      (found) => {
        if (live) setCountries(found.enrolment.jurisdictions);
      },
      (error: unknown) => {
        if (live) setOutcome(refused(error));
      },
    );
    return () => {
      live = false;
    };
  }, [api]);

  const body = newMinorBody(jurisdiction, zone, nickname);
  const submit = (event: FormEvent): void => {
    event.preventDefault();
    if (body === null) return;
    setBusy(true);
    api.createLearner(body).then(
      (learner) => {
        setBusy(false);
        go({ name: 'learner', id: learner.learner_id });
      },
      (error: unknown) => {
        setBusy(false);
        fail(error);
        setOutcome(refused(error));
      },
    );
  };

  return (
    <section data-testid="new-learner">
      <h1 className="title" tabIndex={-1}>
        {t.newLearnerTitle}
      </h1>
      <p>{t.newLearnerNote}</p>
      <form className="form" onSubmit={submit} data-testid="learner-form" noValidate>
        <div className="field">
          <label htmlFor="nickname">{t.nicknameLabel}</label>
          <input id="nickname" type="text" value={nickname} maxLength={40} autoComplete="off" spellCheck={false} aria-describedby="nickname-hint" onChange={(event) => setNickname(event.target.value)} />
          <p id="nickname-hint" className="hint">
            {t.nicknameHint}
          </p>
        </div>
        <div className="field">
          <label htmlFor="jurisdiction">{t.jurisdictionLabel}</label>
          <select id="jurisdiction" value={jurisdiction} onChange={(event) => setJurisdiction(event.target.value)}>
            <option value="">{t.choose}</option>
            {countries.map((country) => (
              <option key={country} value={country}>
                {country}
              </option>
            ))}
          </select>
        </div>
        <div className="field">
          <label htmlFor="zone">{t.timeZoneLabel}</label>
          <input id="zone" type="text" value={zone} maxLength={64} autoComplete="off" spellCheck={false} aria-describedby="zone-hint" onChange={(event) => setZone(event.target.value)} />
          <p id="zone-hint" className="hint">
            {t.timeZoneHint}
          </p>
        </div>
        <LegalBlock id="data_minimisation" headingLevel={3} />
        <div className="actions">
          <button type="submit" className="btn primary" disabled={body === null || busy} data-testid="save-learner">
            {t.addLearnerButton}
          </button>
        </div>
        <Result outcome={outcome} />
      </form>
    </section>
  );
}
