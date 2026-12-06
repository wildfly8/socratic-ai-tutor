// @vitest-environment jsdom
import { cleanup, screen, waitFor, within } from '@testing-library/react';
import { afterEach, describe, expect, it } from 'vitest';
import { format, t } from '../../../src/portal/i18n/messages';
import { adultMe, minorMe, progress } from '../support/data';
import { FakeApi } from '../support/fakes';
import { mountApp } from '../support/render';

afterEach(cleanup);

const open = async (api = new FakeApi(), hash = '#/learners/c1/progress') => {
  const mounted = mountApp({ api, hash });
  await screen.findByRole('heading', { level: 1 });
  await waitFor(() => expect(screen.queryByTestId('loading')).toBeNull());
  return mounted;
};

describe('the progress screen', () => {
  it('shows the sessions and the minutes, and the concepts met, articulated and understood with their days', async () => {
    await open();
    expect(screen.getByTestId('sessions').textContent).toBe(format(t.count, { n: 2 }));
    expect(screen.getByTestId('minutes').textContent).toBe(format(t.limitOption, { n: 21 }));
    const met = screen.getByRole('region', { name: t.conceptsMet });
    expect(within(met).getAllByRole('listitem').map((item) => item.textContent)).toEqual(['fractionsJanuary 18', 'ratiosJanuary 19']);
    const articulated = screen.getByRole('region', { name: t.conceptsArticulated });
    expect(within(articulated).getAllByRole('listitem').map((item) => item.textContent)).toEqual(['fractionsJanuary 18']);
    const understood = screen.getByRole('region', { name: t.conceptsUnderstood });
    expect(within(understood).getAllByRole('listitem').map((item) => item.textContent)).toEqual(['fractions']);
    expect(screen.getByText(t.progressFooter)).toBeTruthy();
  });
  it('marks each day as a date', async () => {
    await open();
    const met = screen.getByRole('region', { name: t.conceptsMet });
    expect(met.querySelector('time')?.getAttribute('datetime')).toBe('2027-01-18');
  });
  it('shows the report as text, from the server, behind a disclosure', async () => {
    await open();
    const text = screen.getByTestId('report-text');
    expect(text.textContent).toBe(progress().text);
    expect(text.closest('details')).toBeTruthy();
  });
  it('shows no text when the server made none, and says when a concept was left out', async () => {
    const api = new FakeApi();
    api.report = progress({ text: null, complete: false });
    await open(api);
    expect(screen.queryByTestId('report-text')).toBeNull();
    expect(screen.getByText(t.progressIncomplete)).toBeTruthy();
  });
  it('says that nothing is recorded when nothing is, and shows no totals', async () => {
    const api = new FakeApi();
    api.report = progress({ met: [], articulated: [], understood: [], sessions_completed: 0, active_minutes: 0, text: null });
    await open(api);
    expect(screen.getByTestId('progress-nothing').textContent).toBe(t.progressNothing);
    expect(screen.queryByTestId('sessions')).toBeNull();
  });
  it('shows sessions and minutes even before the first concept', async () => {
    const api = new FakeApi();
    api.report = progress({ met: [], articulated: [], understood: [], sessions_completed: 1, active_minutes: 9, text: null });
    await open(api);
    expect(screen.queryByTestId('progress-nothing')).toBeNull();
    expect(screen.getByTestId('sessions').textContent).toBe(format(t.count, { n: 1 }));
  });
  it('goes back to the learner for a guardian and to the account for an adult', async () => {
    await open();
    expect(screen.getByText(t.backToLearner).getAttribute('href')).toBe('#/learners/c1');
    cleanup();
    const api = new FakeApi();
    api.identity = adultMe();
    await open(api, '#/me/progress');
    expect(api.calls).toContain('progress self');
    expect(screen.getByText(t.backToAccount).getAttribute('href')).toBe('#/me');
  });
  it('is the one screen of a minors own that shows their progress', async () => {
    const api = new FakeApi();
    api.identity = minorMe();
    await open(api, '#/me/progress');
    expect(api.calls).toContain('progress self');
  });
});
