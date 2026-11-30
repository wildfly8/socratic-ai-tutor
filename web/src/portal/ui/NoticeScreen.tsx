import { usePortal } from './context';
import { Heading, LegalBlock, Link } from './shared';

/** The AI notice, kept in the portal (specs/004-family FR-FAM-9): what the tutor is, what it does and what it does not do. */
export function NoticeScreen() {
  const { t } = usePortal();
  return (
    <section data-testid="notice-screen">
      <Heading>{t.noticeTitle}</Heading>
      <LegalBlock id="ai_notice" headingLevel={3} titled={false} />
      <LegalBlock id="data_minimisation" />
      <p>
        <Link to={{ name: 'home' }}>{t.backToHome}</Link>
      </p>
    </section>
  );
}
