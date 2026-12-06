// @vitest-environment jsdom
import { cleanup, fireEvent, screen, waitFor, within } from '@testing-library/react';
import { afterEach, describe, expect, it } from 'vitest';
import { ApiError } from '../../../src/portal/api/client';
import { t } from '../../../src/portal/i18n/messages';
import { adultMe, minorMe } from '../support/data';
import { FakeApi } from '../support/fakes';
import { mountApp } from '../support/render';

afterEach(cleanup);

describe('the sign-in', () => {
  it('says what it is, and offers each development persona of each kind as a button', async () => {
    mountApp({ signedIn: false });
    await screen.findByTestId('persona-guardian-alpha');
    expect(screen.getByRole('heading', { level: 1 }).textContent).toBe(t.signInTitle);
    expect(screen.getByText(t.signInIntro)).toBeTruthy();
    expect(screen.getByTestId('persona-guardian-alpha').textContent).toBe('alpha');
    expect(screen.getByTestId('persona-guardian-beta').textContent).toBe('beta');
    expect(screen.getByTestId('persona-learner-gamma').textContent).toBe('gamma');
    expect(within(screen.getByTestId('signin-guardian')).getByRole('heading', { level: 2 }).textContent).toBe(t.guardianSignInTitle);
    expect(within(screen.getByTestId('signin-learner')).getByRole('heading', { level: 2 }).textContent).toBe(t.learnerSignInTitle);
  });
  it('offers no way in by an authenticator that is not the development one, and says so', async () => {
    const api = new FakeApi();
    api.options = { ...api.options, guardian: { kind: 'a vendor', choices: ['someone'] } };
    mountApp({ api, signedIn: false });
    await screen.findByTestId('persona-learner-gamma');
    expect(screen.queryByTestId('persona-guardian-someone')).toBeNull();
    expect(within(screen.getByTestId('signin-guardian')).getByText(t.signInUnavailable)).toBeTruthy();
  });
  it('signs a guardian in and shows the household, and a learner in and shows their own screen', async () => {
    mountApp({ signedIn: false });
    fireEvent.click(await screen.findByTestId('persona-guardian-alpha'));
    await screen.findByTestId('home');
    cleanup();
    const api = new FakeApi();
    api.identity = adultMe();
    mountApp({ api, signedIn: false });
    fireEvent.click(await screen.findByTestId('persona-learner-gamma'));
    await screen.findByTestId('account-page');
    expect(api.calls).toContain('signIn learner');
  });
  it('says that it could not sign in, and lets the person try again', async () => {
    const api = new FakeApi();
    api.failWith.set('signIn guardian', new ApiError(401, 'sign_in_failed', null));
    mountApp({ api, signedIn: false });
    fireEvent.click(await screen.findByTestId('persona-guardian-alpha'));
    expect((await screen.findByTestId('signin-problem')).textContent).toBe(t.signInFailed);
    expect(screen.getByTestId('signin-problem').getAttribute('role')).toBe('alert');
    api.failWith.clear();
    fireEvent.click(screen.getByTestId('persona-guardian-alpha'));
    await screen.findByTestId('home');
  });
  it('says that it could not reach the server for the other failures', async () => {
    const api = new FakeApi();
    api.failWith.set('signIn guardian', new ApiError(0, 'network', null));
    mountApp({ api, signedIn: false });
    fireEvent.click(await screen.findByTestId('persona-guardian-alpha'));
    expect((await screen.findByTestId('signin-problem')).textContent).toBe(t.error_network);
  });
  it('says that the options could not be read, when they could not', async () => {
    const api = new FakeApi();
    api.failWith.set('signInOptions', new ApiError(0, 'network', null));
    mountApp({ api, signedIn: false });
    expect((await screen.findByTestId('signin-problem')).textContent).toBe(t.error_network);
  });
  it('turns the buttons off while it signs in, so that a second tap does not sign in twice', async () => {
    const api = new FakeApi();
    api.delay = 30;
    mountApp({ api, signedIn: false });
    fireEvent.click(await screen.findByTestId('persona-guardian-alpha'));
    await waitFor(() => expect((screen.getByTestId('persona-guardian-beta') as HTMLButtonElement).disabled).toBe(true));
    fireEvent.click(screen.getByTestId('persona-guardian-beta'));
    await screen.findByTestId('home');
    expect(api.calls.filter((call) => call === 'signIn guardian')).toHaveLength(1);
  });
  it('lets a minor in with the code that their guardian made, and says when the code is not good', async () => {
    const api = new FakeApi();
    api.identity = minorMe();
    mountApp({ api, signedIn: false });
    const use = (await screen.findByTestId('use-invitation')) as HTMLButtonElement;
    expect(use.disabled).toBe(true);
    fireEvent.change(screen.getByTestId('invitation-code'), { target: { value: 'wrong' } });
    fireEvent.click(use);
    expect((await screen.findByTestId('signin-problem')).textContent).toBe(t.invitationFailed);
    fireEvent.change(screen.getByTestId('invitation-code'), { target: { value: ' good-code ' } });
    fireEvent.click(screen.getByTestId('use-invitation'));
    await screen.findByTestId('minor-home');
    expect(api.bodies).toContain('good-code');
  });
  it('offers to create an account', async () => {
    mountApp({ signedIn: false });
    fireEvent.click(await screen.findByTestId('create-account'));
    await screen.findByTestId('signup');
  });
});
