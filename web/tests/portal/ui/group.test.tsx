// @vitest-environment jsdom
import { cleanup, fireEvent, screen, waitFor, within } from '@testing-library/react';
import { afterEach, describe, expect, it } from 'vitest';
import { ApiError } from '../../../src/portal/api/client';
import { en, format, ko } from '../../../src/portal/i18n/messages';
import { child, consentView, grantedChild, texts } from '../support/data';
import { FakeApi } from '../support/fakes';
import { mountApp } from '../support/render';

afterEach(cleanup);

const GROUP = ['core', 'group_session'];
const inGroup = (overrides = {}) => grantedChild('c1', { consent: { status: 'granted', scopes: GROUP, reconsent_needed: false }, ...overrides });

describe('the consent screen offers the group class scope (FAM-D27), a draft with its own words', () => {
  const open = async (api = new FakeApi(), locale: 'ko' | 'en' = 'ko') => {
    api.consent = consentView('none');
    mountApp({ api, hash: '#/children/c1/consent', locale });
    await screen.findByTestId('consent-form');
    return api;
  };
  it('as a scope of its own, off, after the other scopes, with its title and its text marked as a draft', async () => {
    await open();
    const box = screen.getByTestId('scope-group_session') as HTMLInputElement;
    expect(box.checked).toBe(false);
    expect(box.disabled).toBe(false);
    const labels = within(screen.getByTestId('scopes')).getAllByRole('checkbox').map((item) => item.getAttribute('data-testid'));
    expect(labels).toEqual(['scope-core', 'scope-audio', 'scope-group_session', 'scope-research']);
    expect(screen.getByText('시험 제목 consent_group_session')).toBeTruthy();
    expect(screen.getAllByText(ko.draftBadge).length).toBeGreaterThan(0);
  });
  it('shows the classmate notice and the note about the class companies only once the scope is chosen', async () => {
    await open();
    expect(screen.queryByTestId('classmate-notice')).toBeNull();
    fireEvent.click(screen.getByTestId('scope-group_session'));
    expect(within(screen.getByTestId('classmate-notice')).getByText('시험 제목 classmate_notice')).toBeTruthy();
    expect(screen.getByText('시험 문단 class_disclosure_note 하나')).toBeTruthy();
    fireEvent.click(screen.getByTestId('scope-group_session'));
    expect(screen.queryByTestId('classmate-notice')).toBeNull();
    expect(screen.queryByText('시험 문단 class_disclosure_note 하나')).toBeNull();
  });
  it('is never ticked by the other choices, and is sent only when the guardian chose it', async () => {
    const api = await open();
    fireEvent.click(screen.getByTestId('notice-read'));
    fireEvent.click(screen.getByTestId('scope-audio')); // choosing a scope asks for the list of companies to be read again
    fireEvent.click(screen.getByTestId('disclosure-read'));
    fireEvent.change(screen.getByTestId('evidence'), { target: { value: 'form-1' } });
    fireEvent.click(screen.getByTestId('submit-consent'));
    await waitFor(() => expect(api.calls).toContain('grantConsent c1'));
    expect((api.bodies[0] as { scopes: string[] }).scopes).toEqual(['audio', 'core']);
  });
  it('is sent with core when chosen, and a change that drops it is a change of choice', async () => {
    const api = await open();
    fireEvent.click(screen.getByTestId('notice-read'));
    fireEvent.click(screen.getByTestId('scope-group_session'));
    fireEvent.click(screen.getByTestId('disclosure-read'));
    fireEvent.change(screen.getByTestId('evidence'), { target: { value: 'form-1' } });
    fireEvent.click(screen.getByTestId('submit-consent'));
    await waitFor(() => expect(api.calls).toContain('grantConsent c1'));
    expect((api.bodies[0] as { scopes: string[] }).scopes).toEqual(['core', 'group_session']);
    await waitFor(() => expect(screen.getByTestId('scopes-given').textContent).toContain('시험 제목 consent_group_session'));
    fireEvent.click(await screen.findByTestId('notice-read'));
    fireEvent.click(screen.getByTestId('scope-group_session'));
    fireEvent.click(screen.getByTestId('disclosure-read'));
    fireEvent.click(screen.getByTestId('submit-consent'));
    await waitFor(() => expect(api.calls).toContain('updateConsent c1'));
    expect((api.bodies.at(-1) as { scopes: string[] }).scopes).toEqual(['core']);
  });
  it('speaks English when the page does', async () => {
    await open(new FakeApi(), 'en');
    expect(screen.getByText('Test title consent_group_session')).toBeTruthy();
  });
});

describe('the child page shows the place of the child in group classes', () => {
  const open = async (kid = inGroup(), locale: 'ko' | 'en' = 'ko') => {
    const api = new FakeApi();
    api.kids = [kid];
    mountApp({ api, hash: '#/children/c1', locale });
    await screen.findByTestId('group-panel');
    return api;
  };
  it('says that the child does not take part when the scope was not chosen, with the way to the consent', async () => {
    await open(grantedChild());
    expect(screen.getByTestId('group-not-consented').textContent).toBe(ko.groupNotConsented);
    expect(screen.queryByTestId('group-state')).toBeNull();
    const link = within(screen.getByTestId('group-panel')).getByText(ko.manageConsent) as HTMLAnchorElement;
    expect(link.getAttribute('href')).toBe('#/children/c1/consent');
  });
  it('says whether the child is in a class now and how many class minutes the day has used', async () => {
    await open(inGroup({ group: { in_class: false, limit: { minutes: 60, today_minutes: 60, used_minutes: 25, remaining_minutes: 35 } } }));
    expect(screen.getByTestId('group-state').textContent).toBe(ko.groupNotInClass);
    expect(screen.getByTestId('group-usage').textContent).toBe(format(ko.groupUsageToday, { used: 25, limit: 60 }));
  });
  it('says that the child is in a class, and a lesson cannot start while they are', async () => {
    await open(inGroup({ group: { in_class: true, limit: { minutes: 60, today_minutes: 60, used_minutes: 0, remaining_minutes: 60 } } }));
    expect(screen.getByTestId('group-state').textContent).toBe(ko.groupInClass);
    expect((screen.getByTestId('start-lesson') as HTMLButtonElement).disabled).toBe(true);
    expect(screen.getByTestId('start-block').textContent).toContain(ko.state_in_class);
  });
  it('is in English when the page is', async () => {
    await open(inGroup(), 'en');
    expect(screen.getByTestId('group-state').textContent).toBe(en.groupNotInClass);
  });
  it('does not show the group panel for a child whose deletion was asked for', async () => {
    const api = new FakeApi();
    api.kids = [child('c1', { consent: { status: 'deleted', scopes: [], reconsent_needed: false }, profile: null })];
    mountApp({ api, hash: '#/children/c1' });
    await screen.findByTestId('deleted-note');
    expect(screen.queryByTestId('group-panel')).toBeNull();
  });
});

describe('the household shows a child who is in a class', () => {
  it('with a chip', async () => {
    const api = new FakeApi();
    api.kids = [inGroup({ group: { in_class: true, limit: { minutes: 60, today_minutes: 60, used_minutes: 0, remaining_minutes: 60 } } })];
    mountApp({ api, hash: '' });
    expect((await screen.findByTestId('chip-in-class')).textContent).toBe(ko.chipInClass);
  });
  it('and without one when the child is not', async () => {
    const api = new FakeApi();
    api.kids = [inGroup()];
    mountApp({ api, hash: '' });
    await screen.findByTestId('chip-status');
    expect(screen.queryByTestId('chip-in-class')).toBeNull();
  });
});

describe('the class limit (FAM-D28), apart from the daily limit', () => {
  const open = async (kid = inGroup(), api = new FakeApi()) => {
    api.kids = [kid];
    mountApp({ api, hash: '#/children/c1/limit' });
    await screen.findByTestId('limit-select');
    return api;
  };
  it('offers fifteen to a hundred and twenty minutes by fifteens, starting at what is set, and says that it is a proposal', async () => {
    await open(inGroup({ group: { in_class: false, limit: { minutes: 45, today_minutes: 60, used_minutes: 10, remaining_minutes: 50 } } }));
    const select = screen.getByTestId('group-limit-select') as HTMLSelectElement;
    expect(Array.from(select.options).map((option) => option.value)).toEqual(['15', '30', '45', '60', '75', '90', '105', '120']);
    expect(select.value).toBe('45');
    expect(screen.getByTestId('group-limit-current').textContent).toBe(format(ko.groupLimitCurrent, { n: 45 }));
    expect(screen.getByText(format(ko.groupLimitToday, { n: 60 }))).toBeTruthy();
    expect(screen.getByText(format(ko.groupLimitRemaining, { n: 50 }))).toBeTruthy();
    expect(screen.getByText(ko.groupLimitSeparateNote)).toBeTruthy();
    expect(screen.getByTestId('group-limit-proposal').textContent).toBe(ko.groupLimitProposalNote);
  });
  it('is not offered to a child whose guardian did not choose group classes', async () => {
    await open(grantedChild());
    expect(screen.queryByTestId('group-limit-select')).toBeNull();
    expect(screen.getByTestId('group-limit-none').textContent).toBe(ko.groupLimitNone);
  });
  it('is saved on its own, without touching the daily limit, and says from which day it applies', async () => {
    const api = await open();
    const save = screen.getByTestId('save-group-limit') as HTMLButtonElement;
    expect(save.disabled).toBe(true);
    fireEvent.change(screen.getByTestId('group-limit-select'), { target: { value: '90' } });
    expect(save.disabled).toBe(false);
    fireEvent.click(save);
    await waitFor(() => expect(screen.getByTestId('result').textContent).toBe(format(ko.limitSaved, { date: '1월 19일' })));
    expect(api.calls).toContain('setClassLimit c1');
    expect(api.calls).not.toContain('setLimit c1');
    expect(api.bodies).toEqual([90]);
    await waitFor(() => expect(screen.getByTestId('group-limit-current').textContent).toBe(format(ko.groupLimitCurrent, { n: 90 })));
    expect(screen.getByTestId('limit-current').textContent).toBe(format(ko.limitCurrent, { n: 20 }));
  });
  it('says in plain words why a limit is refused', async () => {
    const api = new FakeApi();
    api.failWith.set('setClassLimit c1', new ApiError(422, 'invalid_request', 'class_limit_out_of_range'));
    await open(inGroup(), api);
    fireEvent.change(screen.getByTestId('group-limit-select'), { target: { value: '30' } });
    fireEvent.click(screen.getByTestId('save-group-limit'));
    await waitFor(() => expect(screen.getByTestId('result').textContent).toBe(ko.state_class_limit_out_of_range));
  });
});

describe('the texts of the catalog that the group scope needs', () => {
  it('are in the test catalog, all drafts', () => {
    const catalog = texts();
    for (const id of ['consent_group_session', 'classmate_notice', 'class_disclosure_note']) expect(catalog.texts[id]?.draft).toBe(true);
  });
});
