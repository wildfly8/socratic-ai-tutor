import { t } from '../i18n/messages';
import { usePortal } from './context';
import { Heading, Link, Loading } from './shared';
import { useLoad } from './useLoad';

/** A minor's own screen (specs/004-family FAM-D38): their nickname, their progress and the AI notice, and nothing that is their guardian's. */
export function MinorHome() {
  const { api, fail } = usePortal();
  const { state, reload } = useLoad(() => api.own(), [api], fail);
  return (
    <section data-testid="minor-home">
      <Heading>{t.minorTitle}</Heading>
      <Loading state={state} retry={reload}>
        {(own) => (own.role === 'minor' ? <p data-testid="minor-nickname">{own.nickname}</p> : null)}
      </Loading>
      <p>{t.minorIntro}</p>
      <p className="actions">
        <Link to={{ name: 'section', subject: { kind: 'self' }, section: 'progress' }} className="btn primary">
          {t.seeProgress}
        </Link>
      </p>
      <p>
        <Link to={{ name: 'notice' }}>{t.aiNoticeLink}</Link>
      </p>
    </section>
  );
}
