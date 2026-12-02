import { useCallback, useEffect, useState, useSyncExternalStore, type MouseEvent } from 'react';
import type { ConsolePorts, Me } from '../api/types';
import { catalogs, format, type Locale } from '../i18n/messages';
import { classOfHash, hashOfClass, type LocationPort } from '../location';
import { browserKey, type NewKey } from '../logic/commands';
import { isSignedOut, messageKeyFor } from '../logic/errors';
import { browserClock, type Clock, type Fatal } from '../logic/stream';
import { ClassScreen } from './ClassScreen';
import { Heading } from './shared';

type Session = { phase: 'loading' } | { phase: 'signedOut' } | { phase: 'failed'; error: unknown } | { phase: 'ready'; me: Me };

interface Page {
  documentElement: { lang: string };
  title: string;
  getElementById(id: string): { focus(): void } | null;
}

export interface AppProps {
  api: ConsolePorts;
  initialLocale: Locale;
  location: LocationPort;
  clock?: Clock;
  newKey?: NewKey;
  page?: Page; // the document, for the language and the title (a test gives it a fake)
}

/** The teacher console: a shell (the skip link, the language), the session, and the class that the address names. */
export function ConsoleApp({ api, initialLocale, location, clock = browserClock, newKey = browserKey, page = document }: AppProps) {
  const [locale, setLocale] = useState<Locale>(initialLocale);
  const [session, setSession] = useState<Session>({ phase: 'loading' });
  const [fatal, setFatal] = useState<Fatal | null>(null);
  const [need, setNeed] = useState<string | null>(null);
  const hash = useSyncExternalStore(location.subscribe, location.getHash);
  const classId = classOfHash(hash);
  const t = catalogs[locale];

  useEffect(() => {
    page.documentElement.lang = locale;
    page.title = need === null ? `${t.consoleTitle} · ${t.appName}` : `${format(t.titleAlert, { title: need })} · ${t.consoleTitle}`;
  }, [page, locale, t, need]);

  const start = useCallback(() => {
    setSession({ phase: 'loading' });
    setFatal(null);
    api.me().then(
      (me) => setSession({ phase: 'ready', me }),
      (error: unknown) => setSession(isSignedOut(error) ? { phase: 'signedOut' } : { phase: 'failed', error }),
    );
  }, [api]);
  useEffect(() => {
    start();
  }, [start]);

  const onFatal = useCallback((why: Fatal): void => {
    if (why === 'signedOut') setSession({ phase: 'signedOut' });
    else setFatal(why);
  }, []);

  // one class: straight to it
  const only = session.phase === 'ready' && session.me.classes.length === 1 ? (session.me.classes[0] ?? null) : null;
  useEffect(() => {
    if (only !== null && classId === null) location.setHash(hashOfClass(only));
  }, [only, classId, location]);

  const skip = (event: MouseEvent): void => {
    event.preventDefault();
    page.getElementById('content')?.focus();
  };

  let body;
  if (session.phase === 'loading') {
    body = (
      <p className="loading" role="status" data-testid="loading">
        {t.loading}
      </p>
    );
  } else if (session.phase === 'failed') {
    body = (
      <div className="result bad" role="alert" data-testid="load-failed">
        <p>{t[messageKeyFor(session.error)]}</p>
        <button type="button" className="btn" onClick={start}>
          {t.retry}
        </button>
      </div>
    );
  } else if (session.phase === 'signedOut') {
    body = (
      <section data-testid="signed-out">
        <Heading>{t.signedOutTitle}</Heading>
        <p>{t.signedOutBody}</p>
        <button type="button" className="btn" onClick={start}>
          {t.retry}
        </button>
      </section>
    );
  } else if (classId === null) {
    body = (
      <section data-testid="chooser">
        <Heading>{t.chooseTitle}</Heading>
        <p className="hint">{t.chooseHint}</p>
        {session.me.classes.length === 0 ? (
          <p data-testid="no-classes">{t.noClasses}</p>
        ) : (
          <ul className="class-list">
            {session.me.classes.map((id) => (
              <li key={id}>
                <a className="btn" href={hashOfClass(id)} data-testid={`class-${id}`}>
                  {format(t.classLabel, { id })}
                </a>
              </li>
            ))}
          </ul>
        )}
      </section>
    );
  } else if (fatal === 'notFound' || !session.me.classes.includes(classId)) {
    body = (
      <div className="result bad" role="alert" data-testid="class-not-found">
        <p>{t.classNotFound}</p>
        <a className="btn" href="#/" data-testid="back-to-classes">
          {t.switchClass}
        </a>
      </div>
    );
  } else {
    body = <ClassScreen key={classId} api={api} classId={classId} t={t} locale={locale} clock={clock} newKey={newKey} onFatal={onFatal} onNeed={setNeed} />;
  }

  return (
    <div className="shell">
      <a className="skip" href="#/" onClick={skip}>
        {t.skipToContent}
      </a>
      <header className="top">
        <span className="brand">{t.appName}</span>
        <span className="product">{t.consoleTitle}</span>
        <div className="tools">
          {session.phase === 'ready' && session.me.classes.length > 1 && classId !== null ? (
            <a className="btn small" href="#/" data-testid="switch-class">
              {t.switchClass}
            </a>
          ) : null}
          <div className="langs" role="group" aria-label={t.language}>
            <button type="button" lang="ko" aria-pressed={locale === 'ko'} onClick={() => setLocale('ko')} data-testid="lang-ko">
              {t.languageNameKo}
            </button>
            <button type="button" lang="en" aria-pressed={locale === 'en'} onClick={() => setLocale('en')} data-testid="lang-en">
              {t.languageNameEn}
            </button>
          </div>
        </div>
      </header>
      <p className="banner draft-banner" role="note" data-testid="draft-banner">
        <span className="draft" title={t.draftBadgeLong}>
          {t.draftBadge}
        </span>
        <span>{t.draftBanner}</span>
      </p>
      <main id="content" className="page" tabIndex={-1}>
        {body}
        <p className="hint privacy" data-testid="privacy-note">
          {t.privacyNote}
        </p>
      </main>
    </div>
  );
}
