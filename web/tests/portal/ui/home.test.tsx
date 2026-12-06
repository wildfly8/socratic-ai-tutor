// @vitest-environment jsdom
import { cleanup, fireEvent, screen, within } from '@testing-library/react';
import { afterEach, describe, expect, it } from 'vitest';
import { ApiError } from '../../../src/portal/api/client';
import { format, t } from '../../../src/portal/i18n/messages';
import { grantedLearner, learner, minorMe } from '../support/data';
import { FakeApi } from '../support/fakes';
import { mountApp } from '../support/render';

afterEach(cleanup);

describe('the household', () => {
  it('says there is no learner yet, and offers to add one and to read about the tutor', async () => {
    const api = new FakeApi();
    api.kids = [];
    mountApp({ api });
    expect((await screen.findByTestId('no-learners')).textContent).toBe(t.noLearners);
    expect(screen.getByText(t.addLearner).getAttribute('href')).toBe('#/learners/new');
    expect(screen.getByText(t.aiNoticeLink).getAttribute('href')).toBe('#/notice');
  });
  it('shows each learner by nickname with where consent stands and the time used today', async () => {
    const api = new FakeApi();
    api.kids = [
      learner('c1', { limit: { minutes: 20, today_minutes: 20, used_minutes: 5, remaining_minutes: 15 } }),
      grantedLearner('c2', { profile: { nickname: 'Dalbit', band: 'minor', jurisdiction: 'region-a', time_zone: 'Region/Zone', contact: null } }),
    ];
    mountApp({ api });
    const first = await screen.findByTestId('learner-c1');
    expect(within(first).getByRole('heading').textContent).toBe('Bori');
    expect(within(first).getByTestId('chip-status').textContent).toBe(t.statusNone);
    expect(within(first).getByText(format(t.usageToday, { used: 5, limit: 20 }))).toBeTruthy();
    expect(within(first).getByText(t.openLearner).getAttribute('href')).toBe('#/learners/c1');
    const second = screen.getByTestId('learner-c2');
    expect(within(second).getByTestId('chip-status').textContent).toBe(t.statusGranted);
    expect(within(second).getByRole('heading').textContent).toBe('Dalbit');
  });
  it('names each state of consent in words and not only in colour', async () => {
    const api = new FakeApi();
    api.kids = [
      learner('a'),
      grantedLearner('b'),
      learner('c', { consent: { status: 'revoked', scopes: [], reconsent_needed: false } }),
    ];
    mountApp({ api });
    await screen.findByTestId('learner-a');
    expect(within(screen.getByTestId('learner-a')).getByTestId('chip-status').textContent).toBe(t.statusNone);
    expect(within(screen.getByTestId('learner-b')).getByTestId('chip-status').textContent).toBe(t.statusGranted);
    expect(within(screen.getByTestId('learner-c')).getByTestId('chip-status').textContent).toBe(t.statusRevoked);
  });
  it('says when a session runs, when notices wait and when consent needs renewing', async () => {
    const api = new FakeApi();
    api.kids = [grantedLearner('c1', { lesson: { running: true }, safety: { pending: ['e1', 'e2'] }, consent: { status: 'granted', scopes: ['core'], reconsent_needed: true } })];
    mountApp({ api });
    const card = await screen.findByTestId('learner-c1');
    expect(within(card).getByText(t.chipSessionRunning)).toBeTruthy();
    expect(within(card).getByText(format(t.chipNotices, { n: 2 }))).toBeTruthy();
    expect(within(card).getByText(t.chipReconsent)).toBeTruthy();
  });
  it('shows a learner whose deletion was asked for without a name', async () => {
    const api = new FakeApi();
    api.kids = [learner('c1', { profile: null, consent: { status: 'deleted', scopes: [], reconsent_needed: false } })];
    mountApp({ api });
    const card = await screen.findByTestId('learner-c1');
    expect(within(card).getByRole('heading').textContent).toBe(t.statusDeleted);
    expect(card.textContent).not.toContain('Bori');
  });
  it('says what went wrong when the learners cannot be read, and tries again on request', async () => {
    const api = new FakeApi();
    api.failWith.set('learners', new ApiError(503, 'lessons_unavailable', null));
    mountApp({ api });
    expect((await screen.findByTestId('load-failed')).textContent).toContain(t.error_lessons_unavailable);
    api.failWith.clear();
    fireEvent.click(screen.getByText(t.retry));
    await screen.findByTestId('learner-c1');
  });
});

describe('a minors own screen', () => {
  it('shows their nickname and the notice, and nothing of a guardians', async () => {
    const api = new FakeApi();
    api.identity = minorMe();
    mountApp({ api });
    expect((await screen.findByTestId('minor-nickname')).textContent).toContain('Mina');
    expect(screen.queryByTestId('home')).toBeNull();
    expect(screen.queryByText(t.addLearner)).toBeNull();
  });
});
