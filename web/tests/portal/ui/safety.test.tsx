// @vitest-environment jsdom
import { cleanup, fireEvent, screen, waitFor, within } from '@testing-library/react';
import { afterEach, describe, expect, it } from 'vitest';
import { ApiError } from '../../../src/portal/api/client';
import { en, format, ko } from '../../../src/portal/i18n/messages';
import { grantedChild } from '../support/data';
import { FakeApi } from '../support/fakes';
import { mountApp } from '../support/render';

afterEach(cleanup);

const waiting = (...causes: string[]): FakeApi => {
  const api = new FakeApi();
  api.kids = [grantedChild('c1', { safety: { pending: causes } })];
  return api;
};
const open = async (api: FakeApi, locale: 'ko' | 'en' = 'ko') => {
  const mounted = mountApp({ api, hash: '#/children/c1/safety', locale });
  await screen.findByRole('heading', { level: 1 });
  await waitFor(() => expect(screen.queryByTestId('loading')).toBeNull());
  return mounted;
};

describe('the safety notices', () => {
  it('says there is nothing to read when nothing waits', async () => {
    await open(waiting());
    expect(screen.getByTestId('no-notices').textContent).toBe(ko.noNotices);
    expect(screen.queryByTestId('legal-safety_notice')).toBeNull();
  });
  it('shows the notice text, marked as a draft, and one entry for each notice that waits, numbered for the guardian and not by id', async () => {
    await open(waiting('event-aaa', 'event-bbb'));
    const block = screen.getByTestId('legal-safety_notice');
    expect(within(block).getByTestId('draft-badge')).toBeTruthy();
    const entries = screen.getAllByTestId('notice');
    expect(entries.map((entry) => entry.querySelector('p')?.textContent)).toEqual([format(ko.noticeNumber, { n: 1, total: 2 }), format(ko.noticeNumber, { n: 2, total: 2 })]);
    expect(document.body.textContent).not.toContain('event-aaa');
  });
  it('confirms a notice by its cause, says so, and leaves the others', async () => {
    const api = waiting('event-aaa', 'event-bbb');
    await open(api);
    fireEvent.click(screen.getAllByTestId('acknowledge')[0]!);
    await waitFor(() => expect(screen.getAllByTestId('notice')).toHaveLength(1));
    expect(api.bodies).toEqual(['event-aaa']);
    expect(screen.getByTestId('result').textContent).toBe(ko.acknowledged);
    expect(screen.getByText(format(ko.noticeNumber, { n: 1, total: 1 }))).toBeTruthy();
  });
  it('confirms the notice whose button was pressed and not the first one', async () => {
    const api = waiting('event-aaa', 'event-bbb', 'event-ccc');
    await open(api);
    fireEvent.click(screen.getAllByTestId('acknowledge')[1]!);
    await waitFor(() => expect(screen.getAllByTestId('notice')).toHaveLength(2));
    expect(api.bodies).toEqual(['event-bbb']);
    fireEvent.click(screen.getAllByTestId('acknowledge')[1]!);
    await waitFor(() => expect(screen.getAllByTestId('notice')).toHaveLength(1));
    expect(api.bodies).toEqual(['event-bbb', 'event-ccc']);
    expect(api.kids[0]?.safety.pending).toEqual(['event-aaa']);
  });
  it('says that a lesson can start when the last notice is confirmed', async () => {
    const api = waiting('event-aaa');
    await open(api);
    fireEvent.click(screen.getByTestId('acknowledge'));
    await waitFor(() => expect(screen.getByTestId('no-notices').textContent).toBe(ko.allAcknowledged));
    expect(screen.getByTestId('result').textContent).toBe(ko.allAcknowledged);
  });
  it('says what the server refused: a notice that is no longer there', async () => {
    const api = waiting('event-aaa');
    api.failWith.set('acknowledge c1', new ApiError(409, 'refused', 'no_such_notice'));
    await open(api);
    fireEvent.click(screen.getByTestId('acknowledge'));
    expect((await screen.findByRole('alert')).textContent).toBe(ko.state_no_such_notice);
  });
  it('does not confirm twice for two taps', async () => {
    const api = waiting('event-aaa', 'event-bbb');
    api.delay = 30;
    await open(api);
    const first = screen.getAllByTestId('acknowledge')[0]!;
    fireEvent.click(first);
    expect((first as HTMLButtonElement).disabled).toBe(true);
    fireEvent.click(first);
    await waitFor(() => expect(screen.getAllByTestId('notice')).toHaveLength(1));
    expect(api.calls.filter((call) => call === 'acknowledge c1')).toHaveLength(1);
  });
  it('is in English when the page is', async () => {
    await open(waiting('event-aaa'), 'en');
    expect(screen.getByText(en.acknowledge)).toBeTruthy();
    expect(screen.getByText(format(en.noticeNumber, { n: 1, total: 1 }))).toBeTruthy();
  });
});
