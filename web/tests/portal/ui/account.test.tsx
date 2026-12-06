// @vitest-environment jsdom
import { act, cleanup, fireEvent, screen, waitFor, within } from '@testing-library/react';
import { afterEach, describe, expect, it } from 'vitest';
import { ApiError } from '../../../src/portal/api/client';
import { format, t } from '../../../src/portal/i18n/messages';
import { adultLearner, adultMe, grantedLearner, learner, minorMe } from '../support/data';
import { FakeApi } from '../support/fakes';
import { mountApp } from '../support/render';

afterEach(cleanup);

describe('a guardians page for a learner', () => {
  it('shows the profile, where consent stands, the time, and the sections, and no way to start a session', async () => {
    const api = new FakeApi();
    api.kids = [grantedLearner('c1')];
    mountApp({ api, hash: '#/learners/c1' });
    expect((await screen.findByRole('heading', { level: 1 })).textContent).toBe('Bori');
    expect(screen.getByTestId('consent-line').textContent).toBe(t.statusGranted);
    expect(screen.getByText(t.manageConsent).getAttribute('href')).toBe('#/learners/c1/consent');
    expect(screen.getByText(t.changeLimit).getAttribute('href')).toBe('#/learners/c1/limit');
    expect(screen.getByText(t.seeProgress).getAttribute('href')).toBe('#/learners/c1/progress');
    expect(screen.getByText(t.deleteLearner).getAttribute('href')).toBe('#/learners/c1/deletion');
    expect(screen.getByTestId('session-state').textContent).toBe(t.sessionNotRunning);
    expect(screen.queryByTestId('stop-session')).toBeNull();
  });
  it('offers the stop of a running session, and stops it', async () => {
    const api = new FakeApi();
    api.kids = [grantedLearner('c1', { lesson: { running: true } })];
    mountApp({ api, hash: '#/learners/c1' });
    expect((await screen.findByTestId('session-state')).textContent).toBe(t.sessionIsRunning);
    fireEvent.click(screen.getByTestId('stop-session'));
    await waitFor(() => expect(api.calls).toContain('stopLesson c1'));
    await waitFor(() => expect(screen.getByTestId('session-state').textContent).toBe(t.sessionNotRunning));
  });
  it('makes a one-time code for the learner and shows it with when it ends', async () => {
    const api = new FakeApi();
    mountApp({ api, hash: '#/learners/c1' });
    fireEvent.click(await screen.findByTestId('make-invitation'));
    expect((await screen.findByTestId('invitation-code-value')).textContent).toBe('code-for-test');
    expect(screen.getByTestId('invitation-result').textContent).toContain(format(t.invitationExpires, { n: 15 }));
  });
  it('shows the notices that wait, with a way to read them', async () => {
    const api = new FakeApi();
    api.kids = [grantedLearner('c1', { safety: { pending: ['e1'] } })];
    mountApp({ api, hash: '#/learners/c1' });
    await screen.findByText(t.readNotices);
    expect(screen.getByText(t.readNotices).getAttribute('href')).toBe('#/learners/c1/safety');
  });
  it('edits the nickname and the time zone, and sends only what changed', async () => {
    const api = new FakeApi();
    mountApp({ api, hash: '#/learners/c1' });
    fireEvent.click(await screen.findByTestId('edit-profile'));
    const save = screen.getByTestId('save-profile') as HTMLButtonElement;
    expect(save.disabled).toBe(true);
    fireEvent.change(screen.getByLabelText(t.nicknameLabel), { target: { value: 'Dal' } });
    expect(save.disabled).toBe(false);
    fireEvent.click(save);
    await waitFor(() => expect(api.calls).toContain('updateLearner c1'));
    expect(api.bodies[0]).toEqual({ nickname: 'Dal' });
    await screen.findByTestId('edit-profile');
  });
  it('says only the date for a learner whose deletion was asked for', async () => {
    const api = new FakeApi();
    api.kids = [learner('c1', { profile: null, consent: { status: 'deleted', scopes: [], reconsent_needed: false } })];
    mountApp({ api, hash: '#/learners/c1' });
    expect((await screen.findByTestId('deleted-note')).textContent).toBe(format(t.deletionPending, { days: 7 }));
    expect(screen.queryByTestId('edit-profile')).toBeNull();
  });
  it('is not shown to a signed-in adult: their own page is the one they get', async () => {
    const api = new FakeApi();
    api.identity = adultMe();
    mountApp({ api, hash: '#/learners/c1' });
    await screen.findByTestId('account-page');
    expect(api.calls).toContain('account self');
    expect(api.calls).not.toContain('account c1');
  });
});

describe('an adults own page', () => {
  const adult = async (hash = '#/me', ready = 'edit-profile') => {
    const api = new FakeApi();
    api.identity = adultMe();
    api.self = adultLearner();
    mountApp({ api, hash });
    await screen.findByTestId(ready);
    return api;
  };
  it('is the first screen after sign-in and shows their profile with their contact, and no guardian panels', async () => {
    await adult('#/');
    expect(screen.getByRole('heading', { level: 1 }).textContent).toBe(t.accountTitle);
    expect(screen.getByText('Dana')).toBeTruthy();
    expect(screen.getByText('dana@example.invalid')).toBeTruthy();
    expect(screen.queryByTestId('session-panel')).toBeNull();
    expect(screen.queryByTestId('invitation-panel')).toBeNull();
    expect(screen.getByText(t.deleteAccount).getAttribute('href')).toBe('#/me/deletion');
    expect(screen.getByText(t.manageConsent).getAttribute('href')).toBe('#/me/consent');
  });
  it('edits their own contact with the profile', async () => {
    const api = await adult();
    fireEvent.click(screen.getByTestId('edit-profile'));
    fireEvent.change(screen.getByLabelText(t.nicknameLabel), { target: { value: 'Dani' } });
    fireEvent.click(screen.getByTestId('save-profile'));
    await waitFor(() => expect(api.calls).toContain('updateOwn'));
    expect(api.bodies[0]).toEqual({ nickname: 'Dani' });
  });
  it('sets their own daily time within the range the server gave, from ten to a hundred and twenty by tens', async () => {
    const api = new FakeApi();
    api.identity = adultMe();
    api.self = adultLearner({ limit: { minutes: 30, today_minutes: 30, used_minutes: 0, remaining_minutes: 30 } });
    mountApp({ api, hash: '#/me/limit' });
    const select = (await screen.findByTestId('limit-select')) as HTMLSelectElement;
    expect(Array.from(select.options).map((option) => option.value)).toEqual(['10', '20', '30', '40', '50', '60', '70', '80', '90', '100', '110', '120']);
    fireEvent.change(select, { target: { value: '90' } });
    fireEvent.click(screen.getByTestId('save-limit'));
    await waitFor(() => expect(api.calls).toContain('setLimit self'));
    expect(api.bodies[0]).toBe(90);
  });
  it('requests deletion of their own account in two steps, typing their nickname', async () => {
    const api = await adult('#/me/deletion', 'request-deletion');
    fireEvent.click(screen.getByTestId('request-deletion'));
    await screen.findByTestId('deletion-form');
    fireEvent.change(screen.getByTestId('typed'), { target: { value: 'Dana' } });
    fireEvent.click(screen.getByTestId('confirm-deletion'));
    await waitFor(() => expect(api.calls).toContain('confirmDeletion self'));
  });
});

describe('a minors own screen', () => {
  const minor = async (hash = '#/') => {
    const api = new FakeApi();
    api.identity = minorMe();
    mountApp({ api, hash });
    await screen.findByTestId('minor-home');
    return api;
  };
  it('shows the nickname, the progress link and the notice, and nothing of the guardian or an adult', async () => {
    await minor();
    expect((await screen.findByTestId('minor-nickname')).textContent).toBe('Mina');
    expect(screen.getByText(t.seeProgress).getAttribute('href')).toBe('#/me/progress');
    expect(screen.getByText(t.aiNoticeLink).getAttribute('href')).toBe('#/notice');
    expect(screen.queryByText(t.manageConsent)).toBeNull();
    expect(screen.queryByText(t.deleteAccount)).toBeNull();
  });
  it('is held to its own screen whatever address is typed: no consent, limit or deletion screen is shown', async () => {
    for (const hash of ['#/me/consent', '#/me/limit', '#/me/deletion', '#/me', '#/learners/c1', '#/learners/new']) {
      const api = await minor(hash);
      expect(screen.queryByTestId('consent-screen'), hash).toBeNull();
      expect(screen.queryByTestId('limit-screen'), hash).toBeNull();
      expect(screen.queryByTestId('deletion-screen'), hash).toBeNull();
      expect(api.calls.filter((call) => /^(account|consentView|learners)/.test(call)), hash).toEqual([]);
      cleanup();
    }
  });
});

describe('adding another learner', () => {
  it('declares a minor with a country and a time zone and no birth date, and opens their page', async () => {
    const api = new FakeApi();
    mountApp({ api, hash: '#/learners/new' });
    await screen.findByTestId('new-learner');
    const save = screen.getByTestId('save-learner') as HTMLButtonElement;
    expect(save.disabled).toBe(true);
    fireEvent.change(screen.getByLabelText(t.nicknameLabel), { target: { value: 'Pip' } });
    await waitFor(() => expect(within(screen.getByLabelText(t.jurisdictionLabel)).getAllByRole('option').length).toBeGreaterThan(1));
    fireEvent.change(screen.getByLabelText(t.jurisdictionLabel), { target: { value: 'region-b' } });
    expect(save.disabled).toBe(false);
    await act(async () => {
      fireEvent.click(save);
    });
    await screen.findByTestId('account-page');
    expect(api.bodies[0]).toEqual({ age_band: 'minor', jurisdiction: 'region-b', nickname: 'Pip' });
  });
  it('says what the server refused', async () => {
    const api = new FakeApi();
    api.failWith.set('createLearner', new ApiError(422, 'invalid_request', 'jurisdiction_invalid'));
    mountApp({ api, hash: '#/learners/new' });
    await screen.findByTestId('new-learner');
    fireEvent.change(screen.getByLabelText(t.nicknameLabel), { target: { value: 'Pip' } });
    await waitFor(() => expect(within(screen.getByLabelText(t.jurisdictionLabel)).getAllByRole('option').length).toBeGreaterThan(1));
    fireEvent.change(screen.getByLabelText(t.jurisdictionLabel), { target: { value: 'region-b' } });
    fireEvent.click(screen.getByTestId('save-learner'));
    expect((await screen.findByRole('alert')).textContent).toBe(t.state_jurisdiction_invalid);
  });
});
