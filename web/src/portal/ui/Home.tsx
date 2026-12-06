import type { Learner } from '../api/types';
import { format, t } from '../i18n/messages';
import { usePortal } from './context';
import { Heading, Link, Loading } from './shared';
import { useLoad } from './useLoad';

export const STATUS_KEY = { none: 'statusNone', granted: 'statusGranted', revoked: 'statusRevoked', deleted: 'statusDeleted' } as const;

function LearnerCard({ learner }: { learner: Learner }) {
  const headingId = `learner-${learner.learner_id}`;
  const deleted = learner.consent.status === 'deleted';
  return (
    <article className="card" aria-labelledby={headingId} data-testid={`learner-${learner.learner_id}`}>
      <h2 id={headingId} className="card-title">
        {learner.profile === null ? t.statusDeleted : learner.profile.nickname}
      </h2>
      <ul className="chips">
        <li className={`chip status-${learner.consent.status}`} data-testid="chip-status">
          {t[STATUS_KEY[learner.consent.status]]}
        </li>
        {learner.consent.reconsent_needed ? <li className="chip warn">{t.chipReconsent}</li> : null}
        {learner.lesson.running ? <li className="chip live">{t.chipSessionRunning}</li> : null}
        {learner.safety.pending.length > 0 ? <li className="chip warn">{format(t.chipNotices, { n: learner.safety.pending.length })}</li> : null}
      </ul>
      {deleted ? null : <p className="muted">{format(t.usageToday, { used: learner.limit.used_minutes, limit: learner.limit.today_minutes })}</p>}
      <Link to={{ name: 'learner', id: learner.learner_id }} className="btn">
        {t.openLearner}
      </Link>
    </article>
  );
}

/** A guardian's home: their learners and where each stands, and the notice about the AI tutor. */
export function Home() {
  const { api, fail } = usePortal();
  const { state, reload } = useLoad(() => api.learners(), [api], fail);
  return (
    <section data-testid="home">
      <Heading>{t.homeTitle}</Heading>
      <Loading state={state} retry={reload}>
        {(learners) =>
          learners.length === 0 ? (
            <p data-testid="no-learners">{t.noLearners}</p>
          ) : (
            <ul className="cards">
              {learners.map((learner) => (
                <li key={learner.learner_id}>
                  <LearnerCard learner={learner} />
                </li>
              ))}
            </ul>
          )
        }
      </Loading>
      <p className="actions">
        <Link to={{ name: 'newLearner' }} className="btn primary">
          {t.addLearner}
        </Link>
      </p>
      <p>
        <Link to={{ name: 'notice' }}>{t.aiNoticeLink}</Link>
      </p>
    </section>
  );
}
