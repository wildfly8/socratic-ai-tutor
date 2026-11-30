import { useCallback, useEffect, useMemo, useState, useSyncExternalStore, type MouseEvent, type ReactNode } from 'react';
import type { Me, PortalPorts, Texts } from '../api/types';
import { catalogs, type Locale } from '../i18n/messages';
import { isSignedOut, messageKeyFor } from '../logic/errors';
import { HOME, formatRoute, parseRoute, type Route } from '../logic/route';
import type { LocationPort } from '../location';
import { ChildPage } from './ChildPage';
import { NewChild } from './ChildForm';
import { ConsentScreen } from './ConsentScreen';
import { DeletionScreen } from './DeletionScreen';
import { Home } from './Home';
import { LimitScreen } from './LimitScreen';
import { NoticeScreen } from './NoticeScreen';
import { ProgressScreen } from './ProgressScreen';
import { SafetyScreen } from './SafetyScreen';
import { SignIn } from './SignIn';
import { PortalCtx, type PortalContext } from './context';

type Session = { phase: 'loading' } | { phase: 'signedOut' } | { phase: 'failed'; error: unknown } | { phase: 'ready'; me: Me; texts: Texts };

interface Page {
  documentElement: { lang: string };
  title: string;
  getElementById(id: string): { focus(): void } | null;
}

export interface AppProps {
  api: PortalPorts;
  initialLocale: Locale;
  location: LocationPort;
  page?: Page; // the document, for the language and the title (a test gives it a fake)
}

function screenFor(route: Route): ReactNode {
  switch (route.name) {
    case 'home':
      return <Home />;
    case 'notice':
      return <NoticeScreen />;
    case 'newChild':
      return <NewChild />;
    case 'child':
      return <ChildPage id={route.id} />;
    case 'section':
      switch (route.section) {
        case 'consent':
          return <ConsentScreen id={route.id} />;
        case 'limit':
          return <LimitScreen id={route.id} />;
        case 'safety':
          return <SafetyScreen id={route.id} />;
        case 'progress':
          return <ProgressScreen id={route.id} />;
        case 'deletion':
          return <DeletionScreen id={route.id} />;
      }
  }
}

/** The portal: a shell (the skip link, the language, the sign-out), the session, and the screen that the address names. */
export function PortalApp({ api, initialLocale, location, page = document }: AppProps) {
  const [locale, setLocale] = useState<Locale>(initialLocale);
  const [session, setSession] = useState<Session>({ phase: 'loading' });
  const hash = useSyncExternalStore(location.subscribe, location.getHash);
  const route = parseRoute(hash);
  const t = catalogs[locale];

  useEffect(() => {
    page.documentElement.lang = locale;
    page.title = `${t.appName} ${t.portalTitle}`;
  }, [page, locale, t]);

  const start = useCallback(() => {
    setSession({ phase: 'loading' });
    api
      .me() // first: a page that is not signed in asks once, and is told so once
      .then(async (me) => ({ me, texts: await api.texts() }))
      .then(
        ({ me, texts }) => setSession({ phase: 'ready', me, texts }),
        (error: unknown) => setSession(isSignedOut(error) ? { phase: 'signedOut' } : { phase: 'failed', error }),
      );
  }, [api]);
  useEffect(() => {
    start();
  }, [start]);

  const refreshTexts = useCallback(async (): Promise<Texts> => {
    const texts = await api.texts();
    setSession((now) => (now.phase === 'ready' ? { ...now, texts } : now));
    return texts;
  }, [api]);
  const fail = useCallback((error: unknown): void => {
    if (isSignedOut(error)) setSession({ phase: 'signedOut' });
  }, []);
  const go = useCallback((to: Route): void => location.setHash(formatRoute(to)), [location]);

  const signOut = (): void => {
    api.signOut().then(
      () => undefined,
      () => undefined, // whatever the server said, this page has no session now
    );
    location.setHash(formatRoute(HOME));
    setSession({ phase: 'signedOut' });
  };
  const skip = (event: MouseEvent): void => {
    event.preventDefault(); // the address's fragment is the portal's route: the link must not change it
    page.getElementById('content')?.focus();
  };

  const context = useMemo<PortalContext | null>(
    () => (session.phase === 'ready' ? { api, t, locale, me: session.me, texts: session.texts, refreshTexts, go, fail } : null),
    [api, t, locale, session, refreshTexts, go, fail],
  );

  let body: ReactNode;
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
    body = <SignIn api={api} t={t} onSignedIn={start} />;
  } else if (context !== null) {
    body = <PortalCtx.Provider value={context}>{screenFor(route)}</PortalCtx.Provider>;
  }

  return (
    <div className="shell">
      <a className="skip" href={formatRoute(HOME)} onClick={skip}>
        {t.skipToContent}
      </a>
      <header className="top">
        <a className="brand" href={formatRoute(HOME)}>
          {t.appName}
        </a>
        <span className="product">{t.portalTitle}</span>
        <div className="tools">
          <div className="langs" role="group" aria-label={t.language}>
            <button type="button" lang="ko" aria-pressed={locale === 'ko'} onClick={() => setLocale('ko')} data-testid="lang-ko">
              {t.languageNameKo}
            </button>
            <button type="button" lang="en" aria-pressed={locale === 'en'} onClick={() => setLocale('en')} data-testid="lang-en">
              {t.languageNameEn}
            </button>
          </div>
          {session.phase === 'ready' ? (
            <button type="button" className="btn small" onClick={signOut} data-testid="sign-out">
              {t.signOut}
            </button>
          ) : null}
        </div>
      </header>
      {session.phase === 'ready' && session.texts.draft ? (
        <p className="banner" role="note" data-testid="draft-banner">
          {t.draftBanner}
        </p>
      ) : null}
      <main id="content" className="page" tabIndex={-1} key={session.phase === 'ready' ? formatRoute(route) : session.phase}>
        {body}
      </main>
    </div>
  );
}
