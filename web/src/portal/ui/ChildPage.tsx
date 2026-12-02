import { useState } from 'react';
import type { Child } from '../api/types';
import { format } from '../i18n/messages';
import { GROUP_SESSION } from '../logic/consent';
import { interestLabel } from '../logic/interests';
import { BLOCK_TEXT, startBlock } from '../logic/lesson';
import { usePortal } from './context';
import { ChildForm } from './ChildForm';
import { Heading, Link, Loading, Result, okay, refused, type Outcome } from './shared';
import { useLoad } from './useLoad';

const STATUS_KEY = { none: 'statusNone', granted: 'statusGranted', revoked: 'statusRevoked', deleted: 'statusDeleted' } as const;

/** Starting and stopping a lesson. The gate decides; the panel says in advance what it will say, and shows what it said in plain words. */
function LessonPanel({ child, reload }: { child: Child; reload: () => void }) {
  const { api, t, me, fail } = usePortal();
  const [outcome, setOutcome] = useState<Outcome | null>(null);
  const [busy, setBusy] = useState(false);
  const block = startBlock(child, me.options.min_start_minutes);

  const act = (run: () => Promise<Outcome>): void => {
    setBusy(true);
    run().then(
      (done) => {
        setBusy(false);
        setOutcome(done);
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

  const start = (): void => act(async () => okay('lessonStarted', { n: (await api.startLesson(child.child_id)).budget_minutes }));
  const stop = (): void =>
    act(async () => {
      await api.stopLesson(child.child_id);
      return okay('lessonStopped');
    });

  return (
    <section className="panel" aria-labelledby="lesson-heading" data-testid="lesson-panel">
      <h2 id="lesson-heading">{t.sectionLesson}</h2>
      {child.lesson.running ? (
        <>
          <p data-testid="lesson-state">{t.lessonIsRunning}</p>
          <button type="button" className="btn danger" disabled={busy} onClick={stop} data-testid="stop-lesson">
            {t.stopLesson}
          </button>
        </>
      ) : (
        <>
          <p data-testid="lesson-state">{t.lessonNotRunning}</p>
          <button type="button" className="btn primary" disabled={busy || block !== null} onClick={start} data-testid="start-lesson">
            {t.startLesson}
          </button>
          {block === null ? null : (
            <p className="note" data-testid="start-block">
              {t[BLOCK_TEXT[block]]}
              {block === 'consent_needed' ? <Link to={{ name: 'section', id: child.child_id, section: 'consent' }}>{t.manageConsent}</Link> : null}
              {block === 'safety_notice_pending' ? <Link to={{ name: 'section', id: child.child_id, section: 'safety' }}>{t.readNotices}</Link> : null}
              {block === 'daily_limit_reached' ? <Link to={{ name: 'section', id: child.child_id, section: 'limit' }}>{t.changeLimit}</Link> : null}
            </p>
          )}
          {block === 'daily_limit_reached' ? <p className="hint">{format(t.limitMinStart, { n: me.options.min_start_minutes })}</p> : null}
        </>
      )}
      <Result outcome={outcome} />
    </section>
  );
}

/** The child's place in live group classes (FAM-2026-12-02): consent to it is a choice of its own, and its minutes are counted apart. */
function GroupPanel({ child }: { child: Child }) {
  const { t } = usePortal();
  const consented = child.consent.status === 'granted' && child.consent.scopes.includes(GROUP_SESSION);
  return (
    <section className="panel" aria-labelledby="group-heading" data-testid="group-panel">
      <h2 id="group-heading">{t.sectionGroup}</h2>
      {consented ? (
        <>
          <p data-testid="group-state">{child.group.in_class ? t.groupInClass : t.groupNotInClass}</p>
          <p data-testid="group-usage">{format(t.groupUsageToday, { used: child.group.limit.used_minutes, limit: child.group.limit.today_minutes })}</p>
          <Link to={{ name: 'section', id: child.child_id, section: 'limit' }} className="btn">
            {t.manageGroup}
          </Link>
        </>
      ) : (
        <>
          <p data-testid="group-not-consented">{t.groupNotConsented}</p>
          <Link to={{ name: 'section', id: child.child_id, section: 'consent' }} className="btn">
            {t.manageConsent}
          </Link>
        </>
      )}
    </section>
  );
}

/** One child: the profile, where consent, time, lessons and notices stand, and the ways to the other screens. */
export function ChildPage({ id }: { id: string }) {
  const { api, t, me, fail } = usePortal();
  const { state, reload } = useLoad(() => api.child(id), [api, id], fail);
  const [editing, setEditing] = useState(false);

  return (
    <section data-testid="child-page">
      <Loading state={state} retry={reload}>
        {(child) => {
          const deleted = child.consent.status === 'deleted';
          return (
            <>
              <Heading>{child.profile === null ? t.statusDeleted : child.profile.nickname}</Heading>
              {deleted ? (
                <p className="note" data-testid="deleted-note">
                  {format(t.deletionPending, { days: me.options.purge_days })}
                </p>
              ) : (
                <>
                  <section className="panel" aria-labelledby="profile-heading">
                    <h2 id="profile-heading">{t.sectionProfile}</h2>
                    {editing ? (
                      <ChildForm
                        mode="edit"
                        child={child}
                        onSaved={() => {
                          setEditing(false);
                          reload();
                        }}
                        onCancel={() => setEditing(false)}
                      />
                    ) : (
                      <>
                        {child.profile === null ? null : (
                          <dl className="facts">
                            <dt>{t.nicknameLabel}</dt>
                            <dd>{child.profile.nickname}</dd>
                            <dt>{t.ageLabel}</dt>
                            <dd>{format(t.childAge, { n: child.profile.age_band })}</dd>
                            <dt>{t.interestsLabel}</dt>
                            <dd>
                              {child.profile.interests.length === 0
                                ? t.interestsNone
                                : child.profile.interests.map((interest) => interestLabel(t, interest)).join(', ')}
                            </dd>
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
                    <p data-testid="consent-line">{t[STATUS_KEY[child.consent.status]]}</p>
                    {child.consent.reconsent_needed ? <p className="note">{t.chipReconsent}</p> : null}
                    <Link to={{ name: 'section', id, section: 'consent' }} className="btn">
                      {t.manageConsent}
                    </Link>
                  </section>
                  <LessonPanel child={child} reload={reload} />
                  <section className="panel" aria-labelledby="limit-heading">
                    <h2 id="limit-heading">{t.sectionLimit}</h2>
                    <p>{format(t.limitCurrent, { n: child.limit.minutes })}</p>
                    <p>{format(t.usageToday, { used: child.limit.used_minutes, limit: child.limit.today_minutes })}</p>
                    <Link to={{ name: 'section', id, section: 'limit' }} className="btn">
                      {t.changeLimit}
                    </Link>
                  </section>
                  <GroupPanel child={child} />
                  {child.safety.pending.length > 0 ? (
                    <section className="panel attention" aria-labelledby="safety-heading">
                      <h2 id="safety-heading">{t.sectionSafety}</h2>
                      <p>{format(t.chipNotices, { n: child.safety.pending.length })}</p>
                      <Link to={{ name: 'section', id, section: 'safety' }} className="btn primary">
                        {t.readNotices}
                      </Link>
                    </section>
                  ) : null}
                  <section className="panel" aria-labelledby="progress-heading">
                    <h2 id="progress-heading">{t.sectionProgress}</h2>
                    <Link to={{ name: 'section', id, section: 'progress' }} className="btn">
                      {t.seeProgress}
                    </Link>
                  </section>
                  <section className="panel danger-zone" aria-labelledby="deletion-heading">
                    <h2 id="deletion-heading">{t.sectionDeletion}</h2>
                    <Link to={{ name: 'section', id, section: 'deletion' }} className="btn danger-outline">
                      {t.deleteChild}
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
