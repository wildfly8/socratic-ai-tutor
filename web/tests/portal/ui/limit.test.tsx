// @vitest-environment jsdom
import { cleanup, fireEvent, screen, waitFor } from '@testing-library/react';
import { afterEach, describe, expect, it } from 'vitest';
import { ApiError } from '../../../src/portal/api/client';
import { en, format, ko } from '../../../src/portal/i18n/messages';
import { child } from '../support/data';
import { FakeApi } from '../support/fakes';
import { mountApp } from '../support/render';

afterEach(cleanup);

const open = async (api = new FakeApi(), locale: 'ko' | 'en' = 'ko') => {
  const mounted = mountApp({ api, hash: '#/children/c1/limit', locale });
  await screen.findByTestId('limit-select');
  return mounted;
};
const select = (): HTMLSelectElement => screen.getByTestId('limit-select') as HTMLSelectElement;
const save = (): HTMLButtonElement => screen.getByTestId('save-limit') as HTMLButtonElement;

describe('the daily time', () => {
  it('offers ten to sixty minutes by fives, starting at what is set, and says what today is', async () => {
    const api = new FakeApi();
    api.kids = [child('c1', { limit: { minutes: 30, today_minutes: 20, used_minutes: 5, remaining_minutes: 15 } })];
    await open(api);
    expect(Array.from(select().options).map((option) => option.value)).toEqual(['10', '15', '20', '25', '30', '35', '40', '45', '50', '55', '60']);
    expect(select().options[0]?.textContent).toBe(format(ko.limitOption, { n: 10 }));
    expect(select().value).toBe('30');
    expect(screen.getByTestId('limit-current').textContent).toBe(format(ko.limitCurrent, { n: 30 }));
    expect(screen.getByText(format(ko.limitToday, { n: 20 }))).toBeTruthy();
    expect(screen.getByText(format(ko.limitRemaining, { n: 15 }))).toBeTruthy();
    expect(screen.getByText(ko.limitAppliesNote)).toBeTruthy();
    expect(screen.getByText(format(ko.limitMinStart, { n: 3 }))).toBeTruthy();
  });
  it('has a label for the choice', async () => {
    await open();
    expect(screen.getByLabelText(ko.limitLabel)).toBe(select());
  });
  it('cannot be saved until another time is chosen', async () => {
    await open();
    expect(save().disabled).toBe(true);
    fireEvent.change(select(), { target: { value: '35' } });
    expect(save().disabled).toBe(false);
    fireEvent.change(select(), { target: { value: '20' } });
    expect(save().disabled).toBe(true);
  });
  it('sends the minutes, says from which day it applies in the readers language, and reads the child again', async () => {
    const api = new FakeApi();
    await open(api);
    fireEvent.change(select(), { target: { value: '35' } });
    fireEvent.click(save());
    await waitFor(() => expect(screen.getByTestId('result').textContent).toBe(format(ko.limitSaved, { date: '1월 19일' })));
    expect(api.bodies).toEqual([35]);
    expect(api.calls).toContain('setLimit c1');
    await waitFor(() => expect(screen.getByTestId('limit-current').textContent).toBe(format(ko.limitCurrent, { n: 35 })));
  });
  it('says the day in English when the page is', async () => {
    await open(new FakeApi(), 'en');
    fireEvent.change(select(), { target: { value: '45' } });
    fireEvent.click(save());
    await waitFor(() => expect(screen.getByTestId('result').textContent).toBe(format(en.limitSaved, { date: 'January 19' })));
  });
  it('shows the nearest choice for a setting that is not one', async () => {
    const api = new FakeApi();
    api.kids = [child('c1', { limit: { minutes: 22, today_minutes: 22, used_minutes: 0, remaining_minutes: 22 } })];
    await open(api);
    expect(select().value).toBe('20');
    expect(save().disabled).toBe(false); // 20 is not what is set: it can be saved
  });
  it('says what the server refused, in a plain state', async () => {
    const api = new FakeApi();
    api.failWith.set('setLimit c1', new ApiError(422, 'invalid_request', 'limit_out_of_range'));
    await open(api);
    fireEvent.change(select(), { target: { value: '55' } });
    fireEvent.click(save());
    expect((await screen.findByRole('alert')).textContent).toBe(ko.state_limit_out_of_range);
  });
  it('does not send twice for two taps', async () => {
    const api = new FakeApi();
    api.delay = 30;
    await open(api);
    fireEvent.change(select(), { target: { value: '35' } });
    fireEvent.click(save());
    fireEvent.click(save());
    await waitFor(() => expect(screen.getByTestId('result').textContent).toContain('1월 19일'));
    expect(api.calls.filter((call) => call === 'setLimit c1')).toHaveLength(1);
  });
  it('says what happened in a live region that was there before it happened, so that a screen reader reads it out', async () => {
    await open();
    const slot = document.querySelector('.result-slot');
    expect(slot?.getAttribute('aria-live')).toBe('polite');
    expect(slot?.children).toHaveLength(0);
    fireEvent.change(select(), { target: { value: '35' } });
    fireEvent.click(save());
    const result = await screen.findByTestId('result');
    expect(document.querySelector('.result-slot')).toBe(slot); // the same region: its content changed, it was not replaced
    expect(slot?.contains(result)).toBe(true);
    expect(result.getAttribute('role')).toBe('status');
  });
  it('goes back to the child', async () => {
    await open();
    expect(screen.getByText(ko.backToChild).getAttribute('href')).toBe('#/children/c1');
  });
});
