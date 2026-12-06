// @vitest-environment jsdom
import { cleanup, fireEvent, screen } from '@testing-library/react';
import { afterEach, describe, expect, it } from 'vitest';
import { ApiError } from '../../../src/portal/api/client';
import { t } from '../../../src/portal/i18n/messages';
import { FakeApi } from '../support/fakes';
import { mountApp } from '../support/render';

afterEach(cleanup);

const open = async (api = new FakeApi()) => {
  const mounted = mountApp({ api, signedIn: false, zone: 'Region/Zone' });
  fireEvent.click(await screen.findByTestId('create-account'));
  await screen.findByTestId('signup-form').catch(() => undefined);
  return mounted;
};
const type = (id: string, value: string): void => void fireEvent.change(screen.getByTestId(id), { target: { value } });
const submit = (): HTMLButtonElement => screen.getByTestId('signup-submit') as HTMLButtonElement;

describe('creating an account', () => {
  it('asks who the account is for, offers the admitted bands, and nothing more until one is chosen', async () => {
    await open();
    expect(screen.getByTestId('declared-under-13')).toBeTruthy();
    expect(screen.getByTestId('declared-minor')).toBeTruthy();
    expect(screen.getByTestId('declared-adult')).toBeTruthy();
    expect(screen.queryByTestId('signup-nickname')).toBeNull();
    expect(screen.getByTestId('legal-declaration_help')).toBeTruthy();
  });
  it('offers only the bands that the deployment admits', async () => {
    const api = new FakeApi();
    api.options = { ...api.options, enrolment: { open: true, bands: ['adult'], jurisdictions: ['region-a'] } };
    await open(api);
    expect(screen.queryByTestId('declared-minor')).toBeNull();
    expect(screen.getByTestId('declared-adult')).toBeTruthy();
  });
  it('refuses a learner under 13 with the text, and asks for nothing', async () => {
    const api = new FakeApi();
    await open(api);
    fireEvent.click(screen.getByTestId('declared-under-13'));
    expect(screen.getByTestId('legal-under_13_refusal')).toBeTruthy();
    expect(screen.queryByTestId('signup-submit')).toBeNull();
    expect(api.calls.filter((call) => call.startsWith('enrol'))).toEqual([]);
  });
  it('says so, and asks for nothing, while the deployment admits nobody', async () => {
    const api = new FakeApi();
    api.options = { ...api.options, enrolment: { open: false, bands: [], jurisdictions: [] } };
    await open(api);
    expect((await screen.findByTestId('signup-closed')).textContent).toContain(t.signUpClosedNote);
    expect(screen.getByTestId('legal-not_open_yet')).toBeTruthy();
    expect(screen.queryByTestId('signup-form')).toBeNull();
  });
  it('creates an adults account from their declaration, with the browsers time zone offered, and signs them in', async () => {
    const api = new FakeApi();
    await open(api);
    fireEvent.click(screen.getByTestId('declared-adult'));
    expect((screen.getByTestId('signup-zone') as HTMLInputElement).value).toBe('Region/Zone');
    expect(submit().disabled).toBe(true);
    type('signup-nickname', 'Dana');
    type('signup-jurisdiction', 'region-a');
    type('signup-channel', 'email');
    type('signup-contact', 'dana@example.invalid');
    expect(submit().disabled).toBe(false);
    fireEvent.click(submit());
    await screen.findByTestId('home');
    expect(api.calls).toContain('enrolAdult');
    expect(api.bodies[0]).toMatchObject({ age_band: 'adult', jurisdiction: 'region-a', time_zone: 'Region/Zone', nickname: 'Dana', channel: 'email', contact: 'dana@example.invalid' });
  });
  it('creates a household for a guardian, with the guardians contact', async () => {
    const api = new FakeApi();
    await open(api);
    fireEvent.click(screen.getByTestId('declared-minor'));
    type('signup-nickname', 'Bori');
    type('signup-jurisdiction', 'region-b');
    type('signup-channel', 'sms');
    type('signup-contact', '+10000000000');
    fireEvent.click(submit());
    await screen.findByTestId('home');
    expect(api.calls).toContain('enrolHousehold');
    expect(api.bodies[0]).toMatchObject({ age_band: 'minor', jurisdiction: 'region-b', nickname: 'Bori', channel: 'sms', guardian_contact: '+10000000000' });
  });
  it('says what the server refused, and stays', async () => {
    const api = new FakeApi();
    api.failWith.set('enrolAdult', new ApiError(422, 'invalid_request', 'contact_invalid'));
    await open(api);
    fireEvent.click(screen.getByTestId('declared-adult'));
    type('signup-nickname', 'Dana');
    type('signup-jurisdiction', 'region-a');
    type('signup-channel', 'email');
    type('signup-contact', 'not-a-contact');
    fireEvent.click(submit());
    expect((await screen.findByRole('alert')).textContent).toBe(t.state_contact_invalid);
    expect(screen.getByTestId('signup-form')).toBeTruthy();
  });
  it('goes back to the sign-in', async () => {
    await open();
    fireEvent.click(screen.getByTestId('back-to-signin'));
    await screen.findByTestId('signin');
  });
});
