// @vitest-environment jsdom
import { cleanup, fireEvent, screen, within } from '@testing-library/react';
import { afterEach, describe, expect, it } from 'vitest';
import { ApiError } from '../../../src/portal/api/client';
import { en, format, ko } from '../../../src/portal/i18n/messages';
import { child, grantedChild } from '../support/data';
import { FakeApi } from '../support/fakes';
import { mountApp } from '../support/render';

afterEach(cleanup);

describe('the household', () => {
  it('says there is no child yet, and offers to add one and to read about the tutor', async () => {
    const api = new FakeApi();
    api.kids = [];
    mountApp({ api });
    expect((await screen.findByTestId('no-children')).textContent).toBe(ko.noChildren);
    expect(screen.getByText(ko.addChild).getAttribute('href')).toBe('#/children/new');
    expect(screen.getByText(ko.aiNoticeLink).getAttribute('href')).toBe('#/notice');
  });
  it('shows each child by nickname with the age, where consent stands, and the time used today', async () => {
    const api = new FakeApi();
    api.kids = [child('c1', { limit: { minutes: 20, today_minutes: 20, used_minutes: 5, remaining_minutes: 15 } }), grantedChild('c2', { profile: { nickname: 'Dalbit', age_band: 4, interests: [] } })];
    mountApp({ api });
    const first = await screen.findByTestId('child-c1');
    expect(within(first).getByRole('heading').textContent).toBe('Bori');
    expect(within(first).getByText(format(ko.childAge, { n: 5 }))).toBeTruthy();
    expect(within(first).getByTestId('chip-status').textContent).toBe(ko.statusNone);
    expect(within(first).getByText(format(ko.usageToday, { used: 5, limit: 20 }))).toBeTruthy();
    expect(within(first).getByText(ko.openChild).getAttribute('href')).toBe('#/children/c1');
    const second = screen.getByTestId('child-c2');
    expect(within(second).getByTestId('chip-status').textContent).toBe(ko.statusGranted);
    expect(within(second).getByRole('heading').textContent).toBe('Dalbit');
  });
  it('names each state of consent in words and not only in colour', async () => {
    const api = new FakeApi();
    api.kids = [
      child('a', { consent: { status: 'none', scopes: [], reconsent_needed: false } }),
      child('b', { consent: { status: 'granted', scopes: ['core'], reconsent_needed: false } }),
      child('c', { consent: { status: 'revoked', scopes: [], reconsent_needed: false } }),
    ];
    mountApp({ api, locale: 'en' });
    await screen.findByTestId('child-a');
    expect(within(screen.getByTestId('child-a')).getByTestId('chip-status').textContent).toBe(en.statusNone);
    expect(within(screen.getByTestId('child-b')).getByTestId('chip-status').textContent).toBe(en.statusGranted);
    expect(within(screen.getByTestId('child-c')).getByTestId('chip-status').textContent).toBe(en.statusRevoked);
  });
  it('says when a lesson runs, when notices wait and when consent needs renewing', async () => {
    const api = new FakeApi();
    api.kids = [grantedChild('c1', { lesson: { running: true }, safety: { pending: ['e1', 'e2'] }, consent: { status: 'granted', scopes: ['core'], reconsent_needed: true } })];
    mountApp({ api });
    const card = await screen.findByTestId('child-c1');
    expect(within(card).getByText(ko.chipLessonRunning)).toBeTruthy();
    expect(within(card).getByText(format(ko.chipNotices, { n: 2 }))).toBeTruthy();
    expect(within(card).getByText(ko.chipReconsent)).toBeTruthy();
  });
  it('shows a child whose deletion was asked for without a name, and says when the information goes', async () => {
    const api = new FakeApi();
    api.kids = [child('c1', { profile: null, consent: { status: 'deleted', scopes: [], reconsent_needed: false } })];
    mountApp({ api });
    const card = await screen.findByTestId('child-c1');
    expect(within(card).getByRole('heading').textContent).toBe(ko.statusDeleted);
    expect(within(card).getByText(format(ko.deletionPending, { days: 7 }))).toBeTruthy();
    expect(card.textContent).not.toContain('Bori');
    expect(within(card).queryByText(new RegExp(ko.usageToday.slice(0, 4)))).toBeNull();
  });
  it('says what went wrong when the children cannot be read, and tries again on request', async () => {
    const api = new FakeApi();
    api.failWith.set('children', new ApiError(503, 'lessons_unavailable', null));
    mountApp({ api });
    expect((await screen.findByTestId('load-failed')).textContent).toContain(ko.error_lessons_unavailable);
    api.failWith.clear();
    fireEvent.click(screen.getByText(ko.retry));
    await screen.findByTestId('child-c1');
  });
  it('is in English when the page is', async () => {
    mountApp({ locale: 'en' });
    await screen.findByTestId('child-c1');
    expect(screen.getByText(en.homeTitle)).toBeTruthy();
    expect(screen.getByText(en.addChild)).toBeTruthy();
  });
});
