// @vitest-environment jsdom
import { cleanup, fireEvent, screen, waitFor, within } from '@testing-library/react';
import { afterEach, describe, expect, it } from 'vitest';
import { ApiError } from '../../../src/portal/api/client';
import { en, format, ko } from '../../../src/portal/i18n/messages';
import { child, grantedChild } from '../support/data';
import { FakeApi } from '../support/fakes';
import { mountApp } from '../support/render';

afterEach(cleanup);

const open = async (api: FakeApi, locale: 'ko' | 'en' = 'ko') => {
  const mounted = mountApp({ api, hash: '#/children/c1', locale });
  await screen.findByRole('heading', { level: 1 }); // the child has been read: until then the page shows that it is loading
  return mounted;
};

describe('a childs page', () => {
  it('shows the profile, where consent stands, the daily time and the ways to every other screen', async () => {
    const api = new FakeApi();
    api.kids = [grantedChild('c1', { limit: { minutes: 25, today_minutes: 20, used_minutes: 5, remaining_minutes: 15 } })];
    await open(api);
    expect(screen.getByRole('heading', { level: 1 }).textContent).toBe('Bori');
    const facts = document.querySelector('dl.facts');
    expect(facts?.textContent).toContain(format(ko.childAge, { n: 5 }));
    expect(facts?.textContent).toContain(ko.interest_music);
    expect(screen.getByTestId('consent-line').textContent).toBe(ko.statusGranted);
    expect(screen.getByText(format(ko.limitCurrent, { n: 25 }))).toBeTruthy();
    expect(screen.getByText(format(ko.usageToday, { used: 5, limit: 20 }))).toBeTruthy();
    const hrefs = Array.from(document.querySelectorAll('a')).map((anchor) => anchor.getAttribute('href'));
    for (const section of ['consent', 'limit', 'progress', 'deletion']) expect(hrefs).toContain(`#/children/c1/${section}`);
    expect(hrefs).toContain('#/');
  });
  it('says so when no interest was chosen, and never leaves the value blank', async () => {
    const api = new FakeApi();
    api.kids = [grantedChild('c1', { profile: { nickname: 'Bori', age_band: 5, interests: [] } })];
    await open(api);
    const values = Array.from(document.querySelectorAll('dl.facts dd')).map((value) => value.textContent);
    expect(values).toEqual(['Bori', format(ko.childAge, { n: 5 }), ko.interestsNone]);
    cleanup();
    await open(api, 'en');
    expect(document.querySelector('dl.facts')?.textContent).toContain(en.interestsNone);
  });
  it('is in English when the page is', async () => {
    await open(new FakeApi(), 'en');
    expect(screen.getByText(en.sectionConsent)).toBeTruthy();
    expect(screen.getByText(en.deleteChild)).toBeTruthy();
  });
  it('offers the notices only when some wait, and says how many', async () => {
    const quiet = new FakeApi();
    quiet.kids = [grantedChild('c1')];
    await open(quiet);
    expect(screen.queryByText(ko.readNotices)).toBeNull();
    cleanup();
    const waiting = new FakeApi();
    waiting.kids = [grantedChild('c1', { safety: { pending: ['e1', 'e2', 'e3'] } })];
    await open(waiting);
    expect(screen.getByText(format(ko.chipNotices, { n: 3 }))).toBeTruthy();
    expect(screen.getAllByText(ko.readNotices)[0]?.getAttribute('href')).toBe('#/children/c1/safety');
  });
  it('says that renewing consent is needed when the list of companies changed', async () => {
    const api = new FakeApi();
    api.kids = [grantedChild('c1', { consent: { status: 'granted', scopes: ['core'], reconsent_needed: true } })];
    await open(api);
    expect(screen.getByText(ko.chipReconsent)).toBeTruthy();
  });
  it('shows nothing of a child whose deletion was asked for but the date, and a way home', async () => {
    const api = new FakeApi();
    api.kids = [child('c1', { profile: null, consent: { status: 'deleted', scopes: [], reconsent_needed: false } })];
    await open(api);
    expect(screen.getByTestId('deleted-note').textContent).toBe(format(ko.deletionPending, { days: 7 }));
    expect(screen.queryByTestId('lesson-panel')).toBeNull();
    expect(screen.queryByTestId('edit-profile')).toBeNull();
    expect(screen.queryByText(ko.manageConsent)).toBeNull();
    expect(screen.queryByText(ko.deleteChild)).toBeNull();
    expect(screen.getByText(ko.backToHome).getAttribute('href')).toBe('#/');
  });
  it('says that the child was not found when the server says so', async () => {
    const api = new FakeApi();
    mountApp({ api, hash: '#/children/not-ours' });
    expect((await screen.findByTestId('load-failed')).textContent).toContain(ko.error_not_found);
  });
});

describe('starting and stopping a lesson', () => {
  it('cannot start without consent, says why and links to the consent screen', async () => {
    await open(new FakeApi());
    expect((screen.getByTestId('start-lesson') as HTMLButtonElement).disabled).toBe(true);
    const reason = screen.getByTestId('start-block');
    expect(reason.textContent).toContain(ko.state_consent_needed);
    expect(within(reason).getByText(ko.manageConsent).getAttribute('href')).toBe('#/children/c1/consent');
    expect(screen.getByTestId('lesson-state').textContent).toBe(ko.lessonNotRunning);
  });
  it('cannot start while a notice waits, and links to the notices', async () => {
    const api = new FakeApi();
    api.kids = [grantedChild('c1', { safety: { pending: ['e1'] } })];
    await open(api);
    const reason = screen.getByTestId('start-block');
    expect(reason.textContent).toContain(ko.state_safety_notice_pending);
    expect(within(reason).getByText(ko.readNotices).getAttribute('href')).toBe('#/children/c1/safety');
  });
  it('cannot start when the day has run out, says the minutes a lesson needs and links to the limit', async () => {
    const api = new FakeApi();
    api.kids = [grantedChild('c1', { limit: { minutes: 20, today_minutes: 20, used_minutes: 18, remaining_minutes: 2 } })];
    await open(api);
    const reason = screen.getByTestId('start-block');
    expect(reason.textContent).toContain(ko.state_daily_limit_reached);
    expect(within(reason).getByText(ko.changeLimit).getAttribute('href')).toBe('#/children/c1/limit');
    expect(screen.getByText(format(ko.limitMinStart, { n: 3 }))).toBeTruthy();
  });
  it('starts a lesson when consent is given, says how long it can last, and then offers to stop it', async () => {
    const api = new FakeApi();
    api.kids = [grantedChild('c1')];
    await open(api);
    expect((screen.getByTestId('start-lesson') as HTMLButtonElement).disabled).toBe(false);
    expect(screen.queryByTestId('start-block')).toBeNull();
    fireEvent.click(screen.getByTestId('start-lesson'));
    await screen.findByTestId('stop-lesson');
    expect(api.calls).toContain('startLesson c1');
    expect(screen.getByTestId('result').textContent).toBe(format(ko.lessonStarted, { n: 12 }));
    expect(screen.getByTestId('lesson-state').textContent).toBe(ko.lessonIsRunning);
    expect(screen.queryByTestId('start-lesson')).toBeNull();
  });
  it('stops the lesson on request, says so, and offers to start again', async () => {
    const api = new FakeApi();
    api.kids = [grantedChild('c1', { lesson: { running: true } })];
    await open(api);
    expect(screen.getByTestId('lesson-state').textContent).toBe(ko.lessonIsRunning);
    fireEvent.click(screen.getByTestId('stop-lesson'));
    await screen.findByTestId('start-lesson');
    expect(api.calls).toContain('stopLesson c1');
    expect(screen.getByTestId('result').textContent).toBe(ko.lessonStopped);
  });
  it('says what the gate said when it refused, in a plain state, and reads the child again', async () => {
    const api = new FakeApi();
    api.kids = [grantedChild('c1')];
    api.failWith.set('startLesson c1', new ApiError(409, 'lesson_not_started', 'lesson_running'));
    await open(api);
    fireEvent.click(screen.getByTestId('start-lesson'));
    await waitFor(() => expect(screen.getByTestId('result').textContent).toBe(ko.state_lesson_running));
    expect(screen.getByRole('alert').textContent).toBe(ko.state_lesson_running);
    expect(api.calls.filter((call) => call === 'child c1').length).toBeGreaterThan(1);
  });
  it('says that the lesson service is not available, without anything else, when it is not', async () => {
    const api = new FakeApi();
    api.kids = [grantedChild('c1')];
    api.failWith.set('startLesson c1', new ApiError(503, 'lessons_unavailable', null));
    await open(api);
    fireEvent.click(screen.getByTestId('start-lesson'));
    await waitFor(() => expect(screen.getByTestId('result').textContent).toBe(ko.error_lessons_unavailable));
  });
  it('turns the button off while it asks, so that two taps are one lesson', async () => {
    const api = new FakeApi();
    api.kids = [grantedChild('c1')];
    api.delay = 30;
    await open(api);
    fireEvent.click(screen.getByTestId('start-lesson'));
    expect((screen.getByTestId('start-lesson') as HTMLButtonElement).disabled).toBe(true);
    fireEvent.click(screen.getByTestId('start-lesson'));
    await screen.findByTestId('stop-lesson');
    expect(api.calls.filter((call) => call === 'startLesson c1')).toHaveLength(1);
  });
  it('is in English when the page is', async () => {
    const api = new FakeApi();
    api.kids = [grantedChild('c1')];
    await open(api, 'en');
    fireEvent.click(screen.getByTestId('start-lesson'));
    await screen.findByTestId('stop-lesson');
    expect(screen.getByTestId('result').textContent).toBe(format(en.lessonStarted, { n: 12 }));
  });
});
