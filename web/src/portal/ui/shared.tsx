import { useEffect, useRef, type ReactNode } from 'react';
import type { MessageKey } from '../i18n/messages';
import { format } from '../i18n/messages';
import { isNotFound, messageKeyFor } from '../logic/errors';
import { HOME, formatRoute, type Route } from '../logic/route';
import { usePortal } from './context';
import type { Loaded } from './useLoad';

/** The heading of a screen: it takes the focus when the screen appears, so that a keyboard or a screen reader starts at the top of what is new. */
export function Heading({ children }: { children: ReactNode }) {
  const ref = useRef<HTMLHeadingElement>(null);
  useEffect(() => {
    ref.current?.focus();
  }, []);
  return (
    <h1 ref={ref} tabIndex={-1} className="title">
      {children}
    </h1>
  );
}

/** A result that a screen shows: what was done, or what was refused (told by a plain state, never an internal code). */
export interface Outcome {
  kind: 'ok' | 'error';
  key: MessageKey;
  values?: Readonly<Record<string, string | number>>;
}

export const okay = (key: MessageKey, values?: Readonly<Record<string, string | number>>): Outcome =>
  values === undefined ? { kind: 'ok', key } : { kind: 'ok', key, values };
export const refused = (error: unknown): Outcome => ({ kind: 'error', key: messageKeyFor(error) });

/** Where a screen says what happened. The live region is there before the first result, so that what is put into it is read out: a polite
 *  announcement for what worked, an alert for what was refused. */
export function Result({ outcome }: { outcome: Outcome | null }) {
  const { t } = usePortal();
  const text = outcome === null ? '' : format(t[outcome.key], outcome.values ?? {});
  return (
    <div className="result-slot" aria-live="polite">
      {outcome === null ? null : outcome.kind === 'ok' ? (
        <div className="result ok" role="status" data-testid="result">
          <p>{text}</p>
        </div>
      ) : (
        <div className="result bad" role="alert" data-testid="result">
          <p>{text}</p>
        </div>
      )}
    </div>
  );
}

export function Link({ to, children, className }: { to: Route; children: ReactNode; className?: string }) {
  return (
    <a href={formatRoute(to)} className={className ?? 'link'}>
      {children}
    </a>
  );
}

export function DraftBadge() {
  const { t } = usePortal();
  return (
    <span className="draft" data-testid="draft-badge" title={t.draftBadgeLong}>
      {t.draftBadge}
    </span>
  );
}

/** One of the server's legal texts, in the reader's language, marked as a draft while the server says it is one. Written nowhere in the page. */
export function LegalBlock({ id, headingLevel = 2, titled = true }: { id: string; headingLevel?: 2 | 3; titled?: boolean }) {
  const { texts, locale } = usePortal();
  const text = texts.texts[id];
  if (text === undefined) return null;
  const body = text[locale];
  const Title = headingLevel === 2 ? 'h2' : 'h3';
  return (
    <section className="legal" data-testid={`legal-${id}`} data-draft={text.draft ? 'true' : 'false'}>
      {titled ? (
        <Title className="legal-title">
          {body.title} {text.draft ? <DraftBadge /> : null}
        </Title>
      ) : text.draft ? (
        <p>
          <DraftBadge />
        </p>
      ) : null}
      {body.paragraphs.map((paragraph, index) => (
        <p key={index}>{paragraph}</p>
      ))}
    </section>
  );
}

/** The title of one of the legal texts, for the label of what it describes; the id itself where the server has no such text. */
export function legalTitle(texts: { texts: Record<string, { ko: { title: string }; en: { title: string } }> }, id: string, locale: 'ko' | 'en'): string {
  const text = texts.texts[id];
  return text === undefined ? id : text[locale].title;
}

/** What a screen shows while it loads and when it could not: the loading line, or the refusal with a way to try again. */
export function Loading<T>({ state, retry, children }: { state: Loaded<T>; retry: () => void; children: (data: T) => ReactNode }) {
  const { t } = usePortal();
  if (state.status === 'loading') {
    return (
      <p className="loading" role="status" data-testid="loading">
        {t.loading}
      </p>
    );
  }
  if (state.status === 'failed') {
    return (
      <div className="result bad" role="alert" data-testid="load-failed">
        <p>{t[messageKeyFor(state.error)]}</p>
        {isNotFound(state.error) ? (
          <Link to={HOME}>{t.backToHome}</Link> // another try would find the same: the way out is home
        ) : (
          <button type="button" className="btn" onClick={retry}>
            {t.retry}
          </button>
        )}
      </div>
    );
  }
  return <>{children(state.data)}</>;
}
