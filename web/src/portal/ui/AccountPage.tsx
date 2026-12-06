import { useState } from 'react';
import type { Invitation, Learner, Subject } from '../api/types';
import { format, t } from '../i18n/messages';
import { usePortal } from './context';
import { STATUS_KEY } from './Home';
import { ProfileEdit } from './LearnerForm';
import { Heading, Link, Loading, Result, okay, refused, type Outcome } from './shared';
import { useLoad } from './useLoad';

/** A guardian's stop of a minor's running session. There is no start here: a learner starts their own from the talk screen (FAM-D38). */
function SessionPanel({ id, learner, reload }: { id: string; learner: Learner; reload: () => void }) {
  const { api, fail } = usePortal();
  const [outcome, setOutcome] = useState<Outcome | null>(null);
  const [busy, setBusy] = useState(false);
  const stop = (): void => {
    setBusy(true);
    api.stopLesson(id).then(
      () => {
        setBusy(false);
        setOutcome(okay('sessionStopped'));
        reload();
      },
      (error: unknown) => {
        setBusy(false);
        fail(error);
        setOutcome(refused(error));
        reload();
      },
    );
  };
  return (
    <section className="panel" aria-labelledby="session-heading" data-testid="session-panel">
      <h2 id="session-heading">{t.sectionSession}</h2>
      <p data-testid="session-state">{learner.lesson.running ? t.sessionIsRunning : t.sessionNotRunning}</p>
      {learner.lesson.running ? (
        <button type="button" className="btn danger" disabled={busy} onClick={stop} data-testid="stop-session">
          {t.stopSession}
        </button>
      ) : (
        <p className="note">{t.sessionStartNote}</p>
      )}
      <Result outcome={outcome} />
    </section>
  );
}

/** A guardian makes a one-time code that lets a minor sign in to their own screen. */
function InvitationPanel({ id }: { id: string }) {
  const { api, fail } = usePortal();
  const [invitation, setInvitation] = useState<Invitation | null>(null);
  const [outcome, setOutcome] = useState<Outcome | null>(null);
  const [busy, setBusy] = useState(false);
  const make = (): void => {
    setBusy(true);
    api.invite(id).then(
      (made) => {
        setBusy(false);
        setInvitation(made);
        setOutcome(null);
      },
      (error: unknown) => {
        setBusy(false);
        fail(error);
        setOutcome(refused(error));
      },
    );
  };
  return (
    <section className="panel" aria-labelledby="invitation-heading" data-testid="invitation-panel">
      <h2 id="invitation-heading">{t.sectionInvitation}</h2>
      <p>{t.invitationHelpGuardian}</p>
      <button type="button" className="btn" disabled={busy} onClick={make} data-testid="make-invitation">
        {t.makeInvitation}
      </button>
      {invitation === null ? null : (
        <p data-testid="invitation-result">
          {t.invitationCodeIs} <strong data-testid="invitation-code-value">{invitation.code}</strong> {format(t.invitationExpires, { n: Math.round(invitation.expires_in_s / 60) })}
        </p>
      )}
      <Result outcome={outcome} />
    </section>
  );
}

/**
 * The account holder's page: a guardian's page for one learner, an adult's page for themself. The same panels for both (the profile,
 * consent, the daily time, safety notices, progress, deletion); a guardian's has the stop of a running session and the sign-in code
 * for the learner besides.
 */
export function AccountPage({ subject }: { subject: Subject }) {
  const { api, me, fail } = usePortal();
  const { state, reload } = useLoad(() => api.account(subject), [api, subject.kind, subject.kind === 'learner' ? subject.id : ''], fail);
  const [editing, setEditing] = useState(false);
  const section = (name: 'consent' | 'limit' | 'safety' | 'progress' | 'deletion') => ({ name: 'section', subject, section: name }) as const;
  const own = subject.kind === 'self';

  return (
    <section data-testid="account-page">
      <Loading state={state} retry={reload}>
        {(learner) => {
          const deleted = learner.consent.status === 'deleted';
          const profile = learner.profile;
          return (
            <>
              <Heading>{profile === null ? t.statusDeleted : own ? t.accountTitle : profile.nickname}</Heading>
              {deleted ? (
                <p className="note" data-testid="deleted-note">
                  {format(t.deletionPending, { days: me.options.purge_days })}
                </p>
              ) : (
                <>
                  <section className="panel" aria-labelledby="profile-heading">
                    <h2 id="profile-heading">{t.sectionProfile}</h2>
                    {editing ? (
                      <ProfileEdit
                        subject={subject}
                        learner={learner}
                        onSaved={() => {
                          setEditing(false);
                          reload();
                        }}
                        onCancel={() => setEditing(false)}
                      />
                    ) : (
                      <>
                        {profile === null ? null : (
                          <dl className="facts">
                            <dt>{t.nicknameLabel}</dt>
                            <dd>{profile.nickname}</dd>
                            <dt>{t.bandLabel}</dt>
                            <dd>{t[profile.band === 'adult' ? 'band_adult' : 'band_minor']}</dd>
                            <dt>{t.jurisdictionFact}</dt>
                            <dd>{profile.jurisdiction}</dd>
                            <dt>{t.timeZoneFact}</dt>
                            <dd>{profile.time_zone}</dd>
                            {profile.contact === null ? null : (
                              <>
                                <dt>{t.contactFact}</dt>
                                <dd>{profile.contact.address}</dd>
                              </>
                            )}
                          </dl>
                        )}
                        <button type="button" className="btn" onClick={() => setEditing(true)} data-testid="edit-profile">
                          {t.edit}
                        </button>
                      </>
                    )}
                  </section>
                  <section className="panel" aria-labelledby="consent-heading">
                    <h2 id="consent-heading">{t.sectionConsent}</h2>
                    <p data-testid="consent-line">{t[STATUS_KEY[learner.consent.status]]}</p>
                    {learner.consent.reconsent_needed ? <p className="note">{t.chipReconsent}</p> : null}
                    <Link to={section('consent')} className="btn">
                      {t.manageConsent}
                    </Link>
                  </section>
                  {subject.kind === 'learner' ? <SessionPanel id={subject.id} learner={learner} reload={reload} /> : null}
                  <section className="panel" aria-labelledby="limit-heading">
                    <h2 id="limit-heading">{t.sectionLimit}</h2>
                    <p>{format(t.limitCurrent, { n: learner.limit.minutes })}</p>
                    <p>{format(t.usageToday, { used: learner.limit.used_minutes, limit: learner.limit.today_minutes })}</p>
                    <Link to={section('limit')} className="btn">
                      {t.changeLimit}
                    </Link>
                  </section>
                  {learner.safety.pending.length > 0 ? (
                    <section className="panel attention" aria-labelledby="safety-heading">
                      <h2 id="safety-heading">{t.sectionSafety}</h2>
                      <p>{format(t.chipNotices, { n: learner.safety.pending.length })}</p>
                      <Link to={section('safety')} className="btn primary">
                        {t.readNotices}
                      </Link>
                    </section>
                  ) : null}
                  <section className="panel" aria-labelledby="progress-heading">
                    <h2 id="progress-heading">{t.sectionProgress}</h2>
                    <Link to={section('progress')} className="btn">
                      {t.seeProgress}
                    </Link>
                  </section>
                  {subject.kind === 'learner' ? <InvitationPanel id={subject.id} /> : null}
                  <section className="panel danger-zone" aria-labelledby="deletion-heading">
                    <h2 id="deletion-heading">{t.sectionDeletion}</h2>
                    <Link to={section('deletion')} className="btn danger-outline">
                      {own ? t.deleteAccount : t.deleteLearner}
                    </Link>
                  </section>
                </>
              )}
              <p>
                <Link to={{ name: 'home' }}>{t.backToHome}</Link>
              </p>
            </>
          );
        }}
      </Loading>
    </section>
  );
}
