import type { Child } from '../api/types';
import { format } from '../i18n/messages';
import { usePortal } from './context';
import { Heading, Link, Loading } from './shared';
import { useLoad } from './useLoad';

const STATUS_KEY = { none: 'statusNone', granted: 'statusGranted', revoked: 'statusRevoked', deleted: 'statusDeleted' } as const;

function ChildCard({ child }: { child: Child }) {
  const { t, me } = usePortal();
  const headingId = `child-${child.child_id}`;
  const deleted = child.consent.status === 'deleted';
  return (
    <article className="card" aria-labelledby={headingId} data-testid={`child-${child.child_id}`}>
      <h2 id={headingId} className="card-title">
        {child.profile === null ? t.statusDeleted : child.profile.nickname}
      </h2>
      {child.profile === null ? null : <p className="muted">{format(t.childAge, { n: child.profile.age_band })}</p>}
      <ul className="chips">
        <li className={`chip status-${child.consent.status}`} data-testid="chip-status">
          {t[STATUS_KEY[child.consent.status]]}
        </li>
        {child.consent.reconsent_needed ? <li className="chip warn">{t.chipReconsent}</li> : null}
        {child.lesson.running ? <li className="chip live">{t.chipLessonRunning}</li> : null}
        {child.group.in_class ? <li className="chip live" data-testid="chip-in-class">{t.chipInClass}</li> : null}
        {child.safety.pending.length > 0 ? <li className="chip warn">{format(t.chipNotices, { n: child.safety.pending.length })}</li> : null}
      </ul>
      {deleted ? (
        <p className="muted">{format(t.deletionPending, { days: me.options.purge_days })}</p>
      ) : (
        <p className="muted">{format(t.usageToday, { used: child.limit.used_minutes, limit: child.limit.today_minutes })}</p>
      )}
      <Link to={{ name: 'child', id: child.child_id }} className="btn">
        {t.openChild}
      </Link>
    </article>
  );
}

/** The household: the children and where each stands, and the notice about the AI tutor. */
export function Home() {
  const { api, t, fail } = usePortal();
  const { state, reload } = useLoad(() => api.children(), [api], fail);
  return (
    <section data-testid="home">
      <Heading>{t.homeTitle}</Heading>
      <Loading state={state} retry={reload}>
        {(children) =>
          children.length === 0 ? (
            <p data-testid="no-children">{t.noChildren}</p>
          ) : (
            <ul className="cards">
              {children.map((child) => (
                <li key={child.child_id}>
                  <ChildCard child={child} />
                </li>
              ))}
            </ul>
          )
        }
      </Loading>
      <p className="actions">
        <Link to={{ name: 'newChild' }} className="btn primary">
          {t.addChild}
        </Link>
      </p>
      <p>
        <Link to={{ name: 'notice' }}>{t.aiNoticeLink}</Link>
      </p>
    </section>
  );
}
