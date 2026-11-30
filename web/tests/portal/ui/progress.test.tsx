// @vitest-environment jsdom
import { cleanup, fireEvent, screen, waitFor, within } from '@testing-library/react';
import { afterEach, describe, expect, it } from 'vitest';
import { en, format, ko } from '../../../src/portal/i18n/messages';
import { progress } from '../support/data';
import { FakeApi } from '../support/fakes';
import { mountApp } from '../support/render';

afterEach(cleanup);

const open = async (api = new FakeApi(), locale: 'ko' | 'en' = 'ko') => {
  const mounted = mountApp({ api, hash: '#/children/c1/progress', locale });
  await screen.findByRole('heading', { level: 1 });
  await waitFor(() => expect(screen.queryByTestId('loading')).toBeNull());
  return mounted;
};

describe('the progress screen', () => {
  it('shows the lessons and the minutes, and the words met, recalled and mastered with their days, in Korean', async () => {
    await open();
    expect(screen.getByTestId('lessons').textContent).toBe(format(ko.count, { n: 2 }));
    expect(screen.getByTestId('minutes').textContent).toBe(format(ko.limitOption, { n: 21 }));
    const met = screen.getByRole('region', { name: ko.wordsMet });
    expect(within(met).getAllByRole('listitem').map((item) => item.textContent)).toEqual(['brave1월 18일', 'calm1월 19일']);
    expect(within(met).getByText(format(ko.count, { n: 2 }))).toBeTruthy();
    const recalled = screen.getByRole('region', { name: ko.wordsRecalled });
    expect(within(recalled).getAllByRole('listitem').map((item) => item.textContent)).toEqual(['brave1월 18일']);
    const mastered = screen.getByRole('region', { name: ko.wordsMastered });
    expect(within(mastered).getAllByRole('listitem').map((item) => item.textContent)).toEqual(['brave']);
    expect(screen.getByText(ko.progressFooter)).toBeTruthy();
  });
  it('writes the days in English when the page is, and asks the server for the report in English', async () => {
    const api = new FakeApi();
    await open(api, 'en');
    expect(api.calls).toContain('progress c1 en');
    const met = screen.getByRole('region', { name: en.wordsMet });
    expect(within(met).getAllByRole('listitem').map((item) => item.textContent)).toEqual(['braveJanuary 18', 'calmJanuary 19']);
    expect(screen.getByTestId('minutes').textContent).toBe(format(en.limitOption, { n: 21 }));
  });
  it('asks again in the other language when the page changes language', async () => {
    const api = new FakeApi();
    await open(api, 'ko');
    expect(api.calls).toContain('progress c1 ko');
    fireEvent.click(screen.getByTestId('lang-en'));
    await waitFor(() => expect(api.calls).toContain('progress c1 en'));
    await waitFor(() => expect(screen.getByRole('region', { name: en.wordsMet })).toBeTruthy());
  });
  it('marks each word as English text and each day as a date', async () => {
    await open();
    const met = screen.getByRole('region', { name: ko.wordsMet });
    expect(within(met).getAllByText('brave')[0]?.getAttribute('lang')).toBe('en');
    expect(met.querySelector('time')?.getAttribute('datetime')).toBe('2027-01-18');
  });
  it('shows the report as text, from the server, behind a disclosure', async () => {
    await open();
    const text = screen.getByTestId('report-text');
    expect(text.textContent).toBe(progress().text);
    expect(text.closest('details')).toBeTruthy();
    expect(screen.getByText(ko.reportAsText)).toBeTruthy();
  });
  it('shows no text when the server made none', async () => {
    const api = new FakeApi();
    api.report = progress({ text: null, complete: false });
    await open(api);
    expect(screen.queryByTestId('report-text')).toBeNull();
    expect(screen.getByText(ko.progressIncomplete)).toBeTruthy();
  });
  it('says that nothing is recorded when nothing is, and shows no totals', async () => {
    const api = new FakeApi();
    api.report = progress({ met: [], recalled: [], mastered: [], lessons_completed: 0, active_minutes: 0, text: null });
    await open(api);
    expect(screen.getByTestId('progress-nothing').textContent).toBe(ko.progressNothing);
    expect(screen.queryByTestId('lessons')).toBeNull();
  });
  it('shows lessons and minutes even before the first word', async () => {
    const api = new FakeApi();
    api.report = progress({ met: [], recalled: [], mastered: [], lessons_completed: 1, active_minutes: 9, text: null });
    await open(api);
    expect(screen.queryByTestId('progress-nothing')).toBeNull();
    expect(screen.getByTestId('lessons').textContent).toBe(format(ko.count, { n: 1 }));
  });
  it('has no score, no comparison, no streak and no word about feelings, in either language', async () => {
    for (const locale of ['ko', 'en'] as const) {
      cleanup();
      await open(new FakeApi(), locale);
      const body = (screen.getByRole('main').textContent ?? '').toLowerCase();
      for (const word of ['score', 'rank', 'streak', 'better', 'worse', 'behind', 'percent', 'happy', 'proud', '점수', '순위', '연속', '기분', '평균']) expect(body, word).not.toContain(word);
    }
  });
  it('goes back to the child', async () => {
    await open();
    expect(screen.getByText(ko.backToChild).getAttribute('href')).toBe('#/children/c1');
  });
});
