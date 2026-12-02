import { act, render } from '@testing-library/react';
import type { View } from '../../../src/console/api/types';
import type { Locale } from '../../../src/console/i18n/messages';
import { ConsoleApp } from '../../../src/console/ui/App';
import { view as makeView, wire } from './data';
import { FakeApi, FakeClock, fakePage, memoryLocation } from './fakes';

let serial = 0;

/** The whole console over a fake server, in a language, at an address: what a teacher would open. */
export async function mountConsole(options: { api?: FakeApi; hash?: string; locale?: Locale; view?: View | null; classes?: string[] } = {}) {
  const api = options.api ?? new FakeApi();
  if (options.classes !== undefined) api.account = { operator_id: 'T-1', classes: options.classes };
  const clock = new FakeClock();
  const location = memoryLocation(options.hash ?? '#/classes/class-1');
  const page = fakePage();
  const view = render(<ConsoleApp api={api} initialLocale={options.locale ?? 'ko'} location={location} clock={clock} newKey={() => `k-${(serial += 1)}`} page={page} />);
  await settle();
  if (options.view !== null) await sayView(api, options.view ?? makeView());
  return { api, clock, location, page, ...view };
}

export const settle = async (): Promise<void> => {
  await act(async () => {
    for (let i = 0; i < 10; i += 1) await Promise.resolve();
  });
};

export async function say(api: FakeApi, message: unknown): Promise<void> {
  await act(async () => {
    api.say(message);
    await Promise.resolve();
  });
}

export const sayView = (api: FakeApi, v: View): Promise<void> => say(api, wire(v));

export async function tick(clock: FakeClock, ms: number): Promise<void> {
  await act(async () => {
    clock.advance(ms);
    for (let i = 0; i < 10; i += 1) await Promise.resolve();
  });
}
