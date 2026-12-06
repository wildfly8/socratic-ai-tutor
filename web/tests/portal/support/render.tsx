import { render } from '@testing-library/react';
import { PortalApp } from '../../../src/portal/ui/App';
import { FakeApi, fakePage, memoryLocation } from './fakes';

/** The whole portal over a fake server, at an address: what a guardian or a learner would open. */
export function mountApp(options: { api?: FakeApi; hash?: string; signedIn?: boolean; zone?: string } = {}) {
  const api = options.api ?? new FakeApi();
  api.signedIn = options.signedIn ?? true;
  const location = memoryLocation(options.hash ?? '');
  const page = fakePage();
  const view = render(<PortalApp api={api} location={location} page={page} defaultTimeZone={options.zone ?? 'Region/Zone'} />);
  return { api, location, page, ...view };
}
