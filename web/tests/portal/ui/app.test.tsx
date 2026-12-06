// @vitest-environment jsdom
import { act, cleanup, fireEvent, screen, waitFor, within } from '@testing-library/react';
import { afterEach, describe, expect, it } from 'vitest';
import { ApiError } from '../../../src/portal/api/client';
import { t } from '../../../src/portal/i18n/messages';
import { FakeApi } from '../support/fakes';
import { texts } from '../support/data';
import { mountApp } from '../support/render';

afterEach(cleanup);

describe('opening the portal', () => {
  it('shows the sign-in to a guardian who has no session, and asks the server once', async () => {
    const { api } = mountApp({ signedIn: false });
    await screen.findByTestId('signin');
    expect(api.calls).toEqual(['me', 'signInOptions']);
    expect(screen.queryByTestId('sign-out')).toBeNull();
  });
  it('shows the household to a guardian who has one, reading the account before the texts', async () => {
    const { api } = mountApp();
    await screen.findByTestId('home');
    expect(api.calls.slice(0, 3)).toEqual(['me', 'texts', 'learners']);
    expect(screen.getByTestId('sign-out')).toBeTruthy();
  });
  it('says so and offers to try again when the server cannot be reached, and goes on when it can', async () => {
    const api = new FakeApi();
    api.signedIn = true;
    api.failWith.set('me', new ApiError(0, 'network', null));
    mountApp({ api });
    const failed = await screen.findByTestId('load-failed');
    expect(failed.textContent).toContain(t.error_network);
    api.failWith.delete('me');
    fireEvent.click(screen.getByText(t.retry));
    await screen.findByTestId('home');
  });
  it('says that the answer was not understood when the account is not the shape promised', async () => {
    const api = new FakeApi();
    api.signedIn = true;
    api.failWith.set('texts', new ApiError(500, 'server_error', null));
    mountApp({ api });
    expect((await screen.findByTestId('load-failed')).textContent).toContain(t.error_server_error);
  });
  it('shows what the address names: a learner, the notice, the household for anything else', async () => {
    const { unmount } = mountApp({ hash: '#/learners/c1' });
    await screen.findByTestId('account-page');
    unmount();
    const second = mountApp({ hash: '#/notice' });
    await screen.findByTestId('notice-screen');
    second.unmount();
    mountApp({ hash: '#/nowhere/at/all' });
    await screen.findByTestId('home');
  });
  it('moves between screens when the address changes, and the title heading takes the focus each time', async () => {
    const { location } = mountApp({ hash: '#/' });
    await screen.findByTestId('home');
    act(() => location.setHash('#/learners/c1'));
    await screen.findByTestId('account-page');
    await waitFor(() => expect(document.activeElement?.tagName).toBe('H1'));
    act(() => location.setHash('#/notice'));
    await screen.findByTestId('notice-screen');
    await waitFor(() => expect(document.activeElement?.tagName).toBe('H1'));
  });
});

describe('the shell', () => {
  it('marks every draft text as a draft until the server says none is', async () => {
    const draft = mountApp();
    expect((await screen.findByTestId('draft-banner')).textContent).toBe(t.draftBanner);
    draft.unmount();
    const api = new FakeApi();
    api.legal = texts(false);
    mountApp({ api });
    await screen.findByTestId('home');
    expect(screen.queryByTestId('draft-banner')).toBeNull();
  });
  it('has a link to skip to the content that moves the focus there and leaves the address alone', async () => {
    const { page, location } = mountApp({ hash: '#/learners/c1' });
    await screen.findByTestId('account-page');
    const skip = screen.getByText(t.skipToContent);
    const notCancelled = fireEvent.click(skip);
    expect(notCancelled).toBe(false); // the browser's own jump to the address is cancelled: the fragment is the portal's route
    expect(page.focused).toEqual(['content']);
    expect(location.hash).toBe('#/learners/c1');
    expect(document.getElementById('content')).toBeTruthy();
  });
  it('has the page as one main region with the content in it', async () => {
    mountApp();
    await screen.findByTestId('home');
    const main = screen.getByRole('main');
    expect(main.id).toBe('content');
    expect(main.querySelector('h1')).toBeTruthy();
  });
});

describe('the session', () => {
  it('goes to the sign-in when a call is told that the session is over, from whatever screen it was made', async () => {
    const api = new FakeApi();
    mountApp({ api, hash: '#/learners/c1/limit' });
    await screen.findByTestId('limit-screen');
    api.failWith.set('setLimit c1', new ApiError(401, 'unauthenticated', null));
    api.signedIn = false;
    fireEvent.change(await screen.findByTestId('limit-select'), { target: { value: '35' } });
    fireEvent.click(screen.getByTestId('save-limit'));
    await screen.findByTestId('signin');
    expect(screen.queryByTestId('limit-screen')).toBeNull();
  });
  it('goes to the sign-in when what a screen loads is refused for want of a session', async () => {
    const api = new FakeApi();
    api.failWith.set('account c1', new ApiError(401, 'unauthenticated', null));
    mountApp({ api, hash: '#/learners/c1' });
    await screen.findByTestId('signin');
  });
  it('stays where it is when a call fails for another reason', async () => {
    const api = new FakeApi();
    api.failWith.set('account c1', new ApiError(404, 'not_found', null));
    mountApp({ api, hash: '#/learners/c1' });
    const failed = await screen.findByTestId('load-failed');
    expect(failed.textContent).toContain(t.error_not_found);
    expect(screen.queryByTestId('signin')).toBeNull();
    expect(within(failed).queryByText(t.retry)).toBeNull(); // asking again would find the same
    expect(within(failed).getByText(t.backToHome).getAttribute('href')).toBe('#/');
  });
  it('offers to try again for a failure that another try may mend, and not a way home', async () => {
    const api = new FakeApi();
    api.failWith.set('account c1', new ApiError(503, 'lessons_unavailable', null));
    mountApp({ api, hash: '#/learners/c1' });
    const failed = await screen.findByTestId('load-failed');
    expect(within(failed).getByText(t.retry)).toBeTruthy();
    expect(within(failed).queryByText(t.backToHome)).toBeNull();
    api.failWith.clear();
    fireEvent.click(within(failed).getByText(t.retry));
    await screen.findByTestId('account-page');
  });
  it('signs a guardian in and then shows the household', async () => {
    const { api } = mountApp({ signedIn: false });
    fireEvent.click(await screen.findByTestId('persona-guardian-alpha'));
    await screen.findByTestId('home');
    expect(api.calls).toContain('signIn guardian');
    expect(api.signedIn).toBe(true);
  });
  it('signs out: the server is told, the address goes home and the sign-in comes back', async () => {
    const { api, location } = mountApp({ hash: '#/learners/c1/limit' });
    await screen.findByTestId('limit-screen');
    fireEvent.click(screen.getByTestId('sign-out'));
    await screen.findByTestId('signin');
    expect(api.calls).toContain('signOut');
    expect(location.hash).toBe('#/');
    expect(screen.queryByTestId('limit-screen')).toBeNull();
  });
  it('signs out of the page even when the server says no', async () => {
    const api = new FakeApi();
    api.failWith.set('signOut', new ApiError(500, 'server_error', null));
    mountApp({ api });
    await screen.findByTestId('home');
    fireEvent.click(screen.getByTestId('sign-out'));
    await screen.findByTestId('signin');
  });
});
