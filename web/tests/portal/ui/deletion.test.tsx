// @vitest-environment jsdom
import { cleanup, fireEvent, screen, waitFor } from '@testing-library/react';
import { afterEach, describe, expect, it } from 'vitest';
import { ApiError } from '../../../src/portal/api/client';
import { en, format, ko } from '../../../src/portal/i18n/messages';
import { challenge, child, grantedChild } from '../support/data';
import { FakeApi } from '../support/fakes';
import { mountApp } from '../support/render';

afterEach(cleanup);

const open = async (api = new FakeApi(), locale: 'ko' | 'en' = 'ko') => {
  const mounted = mountApp({ api, hash: '#/children/c1/deletion', locale });
  await screen.findByRole('heading', { level: 1 });
  await waitFor(() => expect(screen.queryByTestId('loading')).toBeNull());
  return mounted;
};
const confirmButton = (): HTMLButtonElement => screen.getByTestId('confirm-deletion') as HTMLButtonElement;
const type = (value: string): void => {
  fireEvent.change(screen.getByTestId('typed'), { target: { value } });
};

describe('deleting a childs information', () => {
  it('says what deletion is, that it cannot be undone and that the information is removed in days, before anything is asked', async () => {
    await open();
    expect(screen.getByTestId('legal-deletion_info')).toBeTruthy();
    expect(screen.getByTestId('legal-deletion_info').getAttribute('data-draft')).toBe('true');
    expect(screen.getByText(ko.deletionNoUndo)).toBeTruthy();
    expect(screen.getByTestId('request-deletion')).toBeTruthy();
    expect(screen.queryByTestId('deletion-form')).toBeNull();
  });
  it('asks the server for the first step and then for the nickname to be typed, naming it', async () => {
    const api = new FakeApi();
    await open(api);
    fireEvent.click(screen.getByTestId('request-deletion'));
    await screen.findByTestId('deletion-form');
    expect(api.calls).toContain('requestDeletion c1');
    expect(screen.getByText(format(ko.deletionTypePrompt, { name: 'Bori' }))).toBeTruthy();
    expect(confirmButton().disabled).toBe(true);
    expect(screen.getByLabelText(ko.typedLabel)).toBe(screen.getByTestId('typed'));
    expect(api.calls).not.toContain('confirmDeletion c1'); // nothing is deleted by asking
  });
  it('turns the confirmation on only when the nickname is typed, in any case and with any margins', async () => {
    await open();
    fireEvent.click(screen.getByTestId('request-deletion'));
    await screen.findByTestId('deletion-form');
    for (const wrong of ['', 'Bo', 'Bori2', 'delete']) {
      type(wrong);
      expect(confirmButton().disabled, wrong).toBe(true);
    }
    type('  bORI ');
    expect(confirmButton().disabled).toBe(false);
  });
  it('sends the challenge that the server gave and what was typed, and then says that the information goes within days', async () => {
    const api = new FakeApi();
    api.deletion = challenge({ challenge: 'challenge-from-the-server-0f3a' });
    await open(api);
    fireEvent.click(screen.getByTestId('request-deletion'));
    await screen.findByTestId('deletion-form');
    type('bori');
    fireEvent.click(confirmButton());
    await screen.findByTestId('deletion-pending');
    expect(api.bodies).toEqual([{ challenge: 'challenge-from-the-server-0f3a', typed: 'bori' }]);
    expect(screen.getByTestId('result').textContent).toBe(format(ko.deletionRequested, { days: 7 }));
    expect(screen.getByTestId('deletion-pending').textContent).toBe(format(ko.deletionPending, { days: 7 }));
    expect(screen.queryByTestId('deletion-form')).toBeNull();
    expect(screen.getByText(ko.backToHome).getAttribute('href')).toBe('#/');
  });
  it('does not confirm by pressing enter before the nickname is typed', async () => {
    const api = new FakeApi();
    await open(api);
    fireEvent.click(screen.getByTestId('request-deletion'));
    await screen.findByTestId('deletion-form');
    type('nope');
    fireEvent.submit(screen.getByTestId('deletion-form'));
    expect(api.calls).not.toContain('confirmDeletion c1');
  });
  it('says that the nickname is not the nickname when the server says so, and lets it be typed again', async () => {
    const api = new FakeApi();
    api.failWith.set('confirmDeletion c1', new ApiError(409, 'refused', 'confirmation_mismatch'));
    await open(api);
    fireEvent.click(screen.getByTestId('request-deletion'));
    await screen.findByTestId('deletion-form');
    type('bori');
    fireEvent.click(confirmButton());
    expect((await screen.findByRole('alert')).textContent).toBe(ko.state_confirmation_mismatch);
    expect(screen.getByTestId('deletion-form')).toBeTruthy();
  });
  it('starts the step again when the confirmation ran out of time', async () => {
    const api = new FakeApi();
    api.failWith.set('confirmDeletion c1', new ApiError(409, 'refused', 'confirmation_expired'));
    await open(api);
    fireEvent.click(screen.getByTestId('request-deletion'));
    await screen.findByTestId('deletion-form');
    type('bori');
    fireEvent.click(confirmButton());
    await waitFor(() => expect(screen.getByRole('alert').textContent).toBe(ko.state_confirmation_expired));
    expect(screen.queryByTestId('deletion-form')).toBeNull();
    expect(screen.getByTestId('request-deletion')).toBeTruthy();
  });
  it('can be given up after the first step, with nothing deleted', async () => {
    const api = new FakeApi();
    await open(api);
    fireEvent.click(screen.getByTestId('request-deletion'));
    await screen.findByTestId('deletion-form');
    fireEvent.click(screen.getByText(ko.cancel));
    expect(screen.queryByTestId('deletion-form')).toBeNull();
    expect(api.calls).not.toContain('confirmDeletion c1');
  });
  it('says what went wrong when the first step is refused', async () => {
    const api = new FakeApi();
    api.failWith.set('requestDeletion c1', new ApiError(409, 'refused', 'consent_deleted'));
    await open(api);
    fireEvent.click(screen.getByTestId('request-deletion'));
    expect((await screen.findByRole('alert')).textContent).toBe(ko.state_consent_deleted);
  });
  it('shows a child whose deletion was asked for only the date, with no way to ask again', async () => {
    const api = new FakeApi();
    api.kids = [child('c1', { profile: null, consent: { status: 'deleted', scopes: [], reconsent_needed: false } })];
    await open(api);
    expect(screen.getByTestId('deletion-pending').textContent).toBe(format(ko.deletionPending, { days: 7 }));
    expect(screen.queryByTestId('request-deletion')).toBeNull();
  });
  it('is in English when the page is, and names the nickname exactly', async () => {
    const api = new FakeApi();
    api.kids = [grantedChild('c1', { profile: { nickname: 'Dalbit', age_band: 4, interests: [] } })];
    await open(api, 'en');
    fireEvent.click(screen.getByTestId('request-deletion'));
    await screen.findByTestId('deletion-form');
    expect(screen.getByText(format(en.deletionTypePrompt, { name: 'Dalbit' }))).toBeTruthy();
  });
  it('does not ask twice for two taps on the first step', async () => {
    const api = new FakeApi();
    api.delay = 30;
    await open(api);
    fireEvent.click(screen.getByTestId('request-deletion'));
    fireEvent.click(screen.getByTestId('request-deletion'));
    await screen.findByTestId('deletion-form');
    expect(api.calls.filter((call) => call === 'requestDeletion c1')).toHaveLength(1);
  });
});
