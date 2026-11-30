import { render } from '@testing-library/react';
import type { Locale } from '../../../src/portal/i18n/messages';
import { PortalApp } from '../../../src/portal/ui/App';
import { FakeApi, fakePage, memoryLocation } from './fakes';

/** The whole portal over a fake server, at an address, in a language: what a guardian would open. */
export function mountApp(options: { api?: FakeApi; hash?: string; locale?: Locale; signedIn?: boolean } = {}) {
  const api = options.api ?? new FakeApi();
  api.signedIn = options.signedIn ?? true;
  const location = memoryLocation(options.hash ?? '');
  const page = fakePage();
  const view = render(<PortalApp api={api} initialLocale={options.locale ?? 'ko'} location={location} page={page} />);
  return { api, location, page, ...view };
}
