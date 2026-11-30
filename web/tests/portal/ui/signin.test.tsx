// @vitest-environment jsdom
import { cleanup, fireEvent, screen, waitFor } from '@testing-library/react';
import { afterEach, describe, expect, it } from 'vitest';
import { ApiError } from '../../../src/portal/api/client';
import { en, ko } from '../../../src/portal/i18n/messages';
import { FakeApi } from '../support/fakes';
import { mountApp } from '../support/render';

afterEach(cleanup);

describe('the sign-in', () => {
  it('says what it is, and offers each development persona as a button, in the language of the page', async () => {
    mountApp({ signedIn: false, locale: 'ko' });
    await screen.findByTestId('persona-alpha');
    expect(screen.getByRole('heading', { level: 1 }).textContent).toBe(ko.signInTitle);
    expect(screen.getByText(ko.signInDevelopmentNote)).toBeTruthy();
    expect(screen.getByTestId('persona-alpha').textContent).toBe('alpha');
    expect(screen.getByTestId('persona-beta').textContent).toBe('beta');
    expect(screen.getByRole('list', { name: ko.signInAs })).toBeTruthy();
  });
  it('is in English when the page is', async () => {
    mountApp({ signedIn: false, locale: 'en' });
    await screen.findByTestId('signin');
    expect(screen.getByRole('heading', { level: 1 }).textContent).toBe(en.signInTitle);
    expect(screen.getByText(en.signInIntro)).toBeTruthy();
  });
  it('offers no way in when the authenticator is not the development one, and says so', async () => {
    const api = new FakeApi();
    api.options = { kind: 'a vendor', choices: ['someone'] };
    mountApp({ api, signedIn: false });
    await screen.findByText(ko.signInUnavailable);
    expect(screen.queryByTestId('persona-someone')).toBeNull();
    expect(screen.queryByText(ko.signInDevelopmentNote)).toBeNull();
  });
  it('says that it could not sign in, and lets the guardian try again', async () => {
    const api = new FakeApi();
    api.failWith.set('signIn', new ApiError(401, 'sign_in_failed', null));
    mountApp({ api, signedIn: false });
    fireEvent.click(await screen.findByTestId('persona-alpha'));
    expect((await screen.findByTestId('signin-problem')).textContent).toBe(ko.signInFailed);
    expect(screen.getByTestId('signin-problem').getAttribute('role')).toBe('alert');
    api.failWith.clear();
    fireEvent.click(screen.getByTestId('persona-alpha'));
    await screen.findByTestId('home');
  });
  it('says that it could not reach the server for the other failures', async () => {
    const api = new FakeApi();
    api.failWith.set('signIn', new ApiError(0, 'network', null));
    mountApp({ api, signedIn: false });
    fireEvent.click(await screen.findByTestId('persona-alpha'));
    expect((await screen.findByTestId('signin-problem')).textContent).toBe(ko.error_network);
  });
  it('says that the options could not be read, when they could not', async () => {
    const api = new FakeApi();
    api.failWith.set('signInOptions', new ApiError(0, 'network', null));
    mountApp({ api, signedIn: false });
    expect((await screen.findByTestId('signin-problem')).textContent).toBe(ko.error_network);
  });
  it('turns the buttons off while it signs in, so that a second tap does not sign in twice', async () => {
    const api = new FakeApi();
    api.delay = 30;
    mountApp({ api, signedIn: false });
    const button = await screen.findByTestId('persona-alpha');
    fireEvent.click(button);
    await waitFor(() => expect((screen.getByTestId('persona-beta') as HTMLButtonElement).disabled).toBe(true));
    fireEvent.click(screen.getByTestId('persona-beta'));
    await screen.findByTestId('home');
    expect(api.calls.filter((call) => call === 'signIn')).toHaveLength(1);
  });
  it('hands the page its focus at the heading', async () => {
    mountApp({ signedIn: false });
    await screen.findByTestId('signin');
    await waitFor(() => expect(document.activeElement?.tagName).toBe('H1'));
  });
});
