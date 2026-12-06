import { useCallback, useEffect, useMemo, useState, useSyncExternalStore, type MouseEvent, type ReactNode } from 'react';
import type { Me, PortalPorts, Texts } from '../api/types';
import { t } from '../i18n/messages';
import { isSignedOut, messageKeyFor } from '../logic/errors';
import { HOME, formatRoute, parseRoute, type Route, type Section } from '../logic/route';
import type { LocationPort } from '../location';
import { AccountPage } from './AccountPage';
import { ConsentScreen } from './ConsentScreen';
import { DeletionScreen } from './DeletionScreen';
import { Home } from './Home';
import { NewLearner } from './LearnerForm';
import { LimitScreen } from './LimitScreen';
import { MinorHome } from './MinorHome';
import { NoticeScreen } from './NoticeScreen';
import { ProgressScreen } from './ProgressScreen';
import { SafetyScreen } from './SafetyScreen';
import { SignIn } from './SignIn';
import { SignUp } from './SignUp';
import { PortalCtx, type PortalContext } from './context';
import type { Subject } from '../api/types';

type Session = { phase: 'loading' } | { phase: 'signedOut' } | { phase: 'failed'; error: unknown } | { phase: 'ready'; me: Me; texts: Texts };

interface Page {
  documentElement: { lang: string };
  title: string;
  getElementById(id: string): { focus(): void } | null;
}

export interface AppProps {
  api: PortalPorts;
  location: LocationPort;
  page?: Page; // the document, for the language and the title (a test gives it a fake)
  defaultTimeZone?: string; // the browser's own, offered at sign-up
}

function sectionScreen(subject: Subject, section: Section): ReactNode {
  switch (section) {
    case 'consent':
      return <ConsentScreen subject={subject} />;
    case 'limit':
      return <LimitScreen subject={subject} />;
    case 'safety':
      return <SafetyScreen subject={subject} />;
    case 'progress':
      return <ProgressScreen subject={subject} />;
    case 'deletion':
      return <DeletionScreen subject={subject} />;
  }
}

/** The screen that an address names, for the role that is signed in: no role is shown a screen of another's (the server refuses them as well). */
function screenFor(route: Route, me: Me): ReactNode {
  if (route.name === 'notice') return <NoticeScreen />;
  if (me.role === 'guardian') {
    switch (route.name) {
      case 'newLearner':
        return <NewLearner />;
      case 'learner':
        return <AccountPage subject={{ kind: 'learner', id: route.id }} />;
      case 'section':
        return route.subject.kind === 'learner' ? sectionScreen(route.subject, route.section) : <Home />;
      default:
        return <Home />;
    }
  }
  if (me.role === 'adult') {
    return route.name === 'section' && route.subject.kind === 'self' ? sectionScreen(route.subject, route.section) : <AccountPage subject={{ kind: 'self' }} />;
  }
  // a minor's own screen is read-only: their progress and the notice
  return route.name === 'section' && route.subject.kind === 'self' && route.section === 'progress' ? <ProgressScreen subject={route.subject} /> : <MinorHome />;
}

/** The portal: a shell (the skip link, the sign-out), the session, and the screen that the address names. */
export function PortalApp({ api, location, page = document, defaultTimeZone = '' }: AppProps) {
  const [session, setSession] = useState<Session>({ phase: 'loading' });
  const [signingUp, setSigningUp] = useState(false);
  const hash = useSyncExternalStore(location.subscribe, location.getHash);
  const route = parseRoute(hash);

  useEffect(() => {
    page.documentElement.lang = 'en';
    page.title = `${t.appName} ${t.portalTitle}`;
  }, [page]);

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
    setSigningUp(false);
    setSession({ phase: 'signedOut' });
  };
  const skip = (event: MouseEvent): void => {
    event.preventDefault(); // the address's fragment is the portal's route: the link must not change it
    page.getElementById('content')?.focus();
  };

  const context = useMemo<PortalContext | null>(
    () => (session.phase === 'ready' ? { api, me: session.me, texts: session.texts, refreshTexts, go, fail } : null),
    [api, session, refreshTexts, go, fail],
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
    body = signingUp ? (
      <SignUp api={api} defaultTimeZone={defaultTimeZone} onSignedIn={start} onBack={() => setSigningUp(false)} />
    ) : (
      <SignIn api={api} onSignedIn={start} onCreate={() => setSigningUp(true)} />
    );
  } else if (context !== null) {
    body = <PortalCtx.Provider value={context}>{screenFor(route, session.me)}</PortalCtx.Provider>;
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
      <main id="content" className="page" tabIndex={-1} key={session.phase === 'ready' ? formatRoute(route) : `${session.phase}${signingUp ? '-up' : ''}`}>
        {body}
      </main>
    </div>
  );
}
