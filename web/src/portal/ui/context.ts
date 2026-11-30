import { createContext, useContext } from 'react';
import type { Me, PortalPorts, Texts } from '../api/types';
import type { Catalog, Locale } from '../i18n/messages';
import type { Route } from '../logic/route';

/** What every screen is given: the server, the words, the guardian's account and the way to go somewhere or to say that a call failed. */
export interface PortalContext {
  api: PortalPorts;
  t: Catalog;
  locale: Locale;
  me: Me;
  texts: Texts;
  refreshTexts: () => Promise<Texts>; // the legal texts as the server has them now (a screen that asks for consent reads them afresh)
  go: (route: Route) => void;
  fail: (error: unknown) => void; // a call failed: the session is over when the server says so
}

export const PortalCtx = createContext<PortalContext | null>(null);

export function usePortal(): PortalContext {
  const value = useContext(PortalCtx);
  if (value === null) throw new Error('a screen was drawn outside the portal');
  return value;
}
