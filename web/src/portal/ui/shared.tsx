import { useEffect, useRef, type ReactNode } from 'react';
import type { LegalText, Subject } from '../api/types';
import { format, t, type MessageKey } from '../i18n/messages';
import { isNotFound, messageKeyFor } from '../logic/errors';
import { HOME, formatRoute, pageOf, type Route } from '../logic/route';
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

/** The way back from a section to the page of the account that it hangs from. */
export function BackLink({ subject }: { subject: Subject }) {
  return (
    <p>
      <Link to={pageOf(subject)}>{subject.kind === 'self' ? t.backToAccount : t.backToLearner}</Link>
    </p>
  );
}

export function DraftBadge() {
  return (
    <span className="draft" data-testid="draft-badge" title={t.draftBadgeLong}>
      {t.draftBadge}
    </span>
  );
}

/** A legal text of the server's, marked as a draft while the server says it is one. Written nowhere in the page. */
export function LegalView({ text, id, headingLevel = 2, titled = true }: { text: LegalText | undefined; id: string; headingLevel?: 2 | 3; titled?: boolean }) {
  if (text === undefined) return null;
  const Title = headingLevel === 2 ? 'h2' : 'h3';
  return (
    <section className="legal" data-testid={`legal-${id}`} data-draft={text.draft ? 'true' : 'false'}>
      {titled ? (
        <Title className="legal-title">
          {text.title} {text.draft ? <DraftBadge /> : null}
        </Title>
      ) : text.draft ? (
        <p>
          <DraftBadge />
        </p>
      ) : null}
      {text.paragraphs.map((paragraph, index) => (
        <p key={index}>{paragraph}</p>
      ))}
    </section>
  );
}

/** One of the legal texts that the signed-in portal holds, by its id. */
export function LegalBlock({ id, headingLevel = 2, titled = true }: { id: string; headingLevel?: 2 | 3; titled?: boolean }) {
  const { texts } = usePortal();
  return <LegalView text={texts.texts[id]} id={id} headingLevel={headingLevel} titled={titled} />;
}

/** The title of one of the legal texts, for the label of what it describes; the id itself where the server has no such text. */
export function legalTitle(texts: { texts: Record<string, { title: string }> }, id: string): string {
  const text = texts.texts[id];
  return text === undefined ? id : text.title;
}

/** What a screen shows while it loads and when it could not: the loading line, or the refusal with a way to try again. */
export function Loading<T>({ state, retry, children }: { state: Loaded<T>; retry: () => void; children: (data: T) => ReactNode }) {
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
