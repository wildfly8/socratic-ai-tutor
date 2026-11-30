// @vitest-environment jsdom
import { cleanup, fireEvent, screen, waitFor, within } from '@testing-library/react';
import { afterEach, describe, expect, it } from 'vitest';
import { ApiError } from '../../../src/portal/api/client';
import { en, ko } from '../../../src/portal/i18n/messages';
import { OFFER_VERSION, consentView, offer, processor, texts } from '../support/data';
import { FakeApi } from '../support/fakes';
import { mountApp } from '../support/render';

afterEach(cleanup);

const open = async (api = new FakeApi(), locale: 'ko' | 'en' = 'ko') => {
  const mounted = mountApp({ api, hash: '#/children/c1/consent', locale });
  await screen.findByTestId('consent-form');
  return mounted;
};
const box = (id: string): HTMLInputElement => screen.getByTestId(id) as HTMLInputElement;
const submit = (): HTMLButtonElement => screen.getByTestId('submit-consent') as HTMLButtonElement;
const readEverything = (reference = 'form-synthetic-1'): void => {
  fireEvent.click(box('notice-read'));
  fireEvent.click(box('disclosure-read'));
  fireEvent.change(screen.getByTestId('evidence'), { target: { value: reference } });
};

describe('giving consent', () => {
  it('shows the AI notice first, then the scopes with the lesson first and chosen, then the companies', async () => {
    await open();
    expect(screen.getByTestId('consent-status').textContent).toBe(ko.consentNoneLine);
    const order = Array.from(document.querySelectorAll('[data-testid]')).map((element) => element.getAttribute('data-testid'));
    const at = (id: string): number => order.indexOf(id);
    expect(at('legal-ai_notice')).toBeLessThan(at('scopes'));
    expect(at('scopes')).toBeLessThan(at('processors'));
    expect(at('scope-core')).toBeLessThan(at('scope-audio'));
    expect(at('scope-audio')).toBeLessThan(at('scope-research'));
    expect(box('scope-core').checked).toBe(true);
    expect(box('scope-core').disabled).toBe(true); // the lesson cannot be dropped
    expect(box('scope-audio').checked).toBe(false);
    expect(box('scope-research').checked).toBe(false);
  });
  it('writes the scopes by the titles of the servers texts and shows each text, every one marked as a draft', async () => {
    await open();
    expect(screen.getByLabelText('시험 제목 consent_core')).toBeTruthy();
    expect(screen.getByLabelText('시험 제목 consent_audio')).toBeTruthy();
    for (const id of ['ai_notice', 'consent_intro', 'consent_core', 'consent_audio', 'consent_research', 'disclosure_intro', 'form_reference_help']) {
      const block = screen.getByTestId(`legal-${id}`);
      expect(block.getAttribute('data-draft'), id).toBe('true');
      expect(within(block).getByTestId('draft-badge').textContent, id).toBe(ko.draftBadge);
    }
  });
  it('shows no draft mark on a text that the server says is approved', async () => {
    const api = new FakeApi();
    api.legal = texts(false);
    await open(api);
    expect(screen.queryByTestId('draft-badge')).toBeNull();
    expect(screen.getByTestId('legal-ai_notice').getAttribute('data-draft')).toBe('false');
  });
  it('is in English when the page is, with the servers English texts', async () => {
    await open(new FakeApi(), 'en');
    expect(screen.getByLabelText('Test title consent_core')).toBeTruthy();
    expect(screen.getByText('Test paragraph ai_notice one')).toBeTruthy();
    expect(screen.getByText(en.noticeReadLabel)).toBeTruthy();
    expect(screen.getByTestId('consent-status').textContent).toBe(en.consentNoneLine);
  });
  it('shows exactly the companies that the chosen scopes need, as the registry gives them, and changes the list with the choice', async () => {
    await open();
    const names = (): string[] => screen.getAllByTestId('processor').map((card) => within(card).getAllByRole('definition')[0]?.textContent ?? '');
    expect(names()).toEqual(['Alpha Speech', 'Beta Speech']);
    fireEvent.click(box('scope-audio'));
    expect(names()).toEqual(['Alpha Speech', 'Beta Speech', 'Gamma Speech']);
    fireEvent.click(box('scope-audio'));
    expect(names()).toEqual(['Alpha Speech', 'Beta Speech']);
    const card = screen.getAllByTestId('processor')[0]!;
    expect(card.textContent).toContain('Alpha Inc');
    expect(card.textContent).toContain('koreacentral');
    expect(card.textContent).toContain('purpose of Alpha');
    expect(card.textContent).toContain('transcripts, audio');
    expect(within(card).getAllByRole('definition').every((definition) => definition.getAttribute('lang') === 'en')).toBe(true); // the registry is English
  });
  it('cannot be sent until the notice and the companies are read and the reference is written, and says what is missing', async () => {
    await open();
    expect(submit().disabled).toBe(true);
    const lacking = (): string[] => Array.from(screen.getByTestId('lacking').querySelectorAll('li')).map((item) => item.textContent ?? '');
    expect(lacking()).toEqual([ko.missingNotice, ko.missingDisclosure, ko.missingForm]);
    fireEvent.click(box('notice-read'));
    expect(lacking()).toEqual([ko.missingDisclosure, ko.missingForm]);
    fireEvent.click(box('disclosure-read'));
    expect(lacking()).toEqual([ko.missingForm]);
    fireEvent.change(screen.getByTestId('evidence'), { target: { value: '  ' } });
    expect(submit().disabled).toBe(true);
    fireEvent.change(screen.getByTestId('evidence'), { target: { value: 'form-synthetic-1' } });
    expect(submit().disabled).toBe(false);
    expect(screen.queryByTestId('lacking')).toBeNull();
  });
  it('asks the list of companies to be read again whenever the scopes change', async () => {
    await open();
    readEverything();
    expect(submit().disabled).toBe(false);
    fireEvent.click(box('scope-audio'));
    expect(box('disclosure-read').checked).toBe(false);
    expect(submit().disabled).toBe(true);
  });
  it('sends the scopes, the companies that were shown, the notice that was read and the reference, and then shows consent as given', async () => {
    const { api } = await open();
    fireEvent.click(box('scope-audio'));
    readEverything('  form-synthetic-1 ');
    fireEvent.click(submit());
    await waitFor(() => expect(screen.getByTestId('consent-status').textContent).toBe(ko.consentGivenLine));
    expect(api.bodies).toEqual([
      {
        scopes: ['audio', 'core'],
        accepted_disclosure: ['hash-Alpha', 'hash-Beta', 'hash-Gamma'],
        ai_notice_version: OFFER_VERSION,
        evidence_ref: 'form-synthetic-1',
        research_assent: false,
      },
    ]);
    expect(api.calls).toContain('grantConsent c1');
    expect(screen.getByTestId('result').textContent).toBe(ko.consentRecorded);
  });
  it('asks for the childs assent when research is chosen, shows the text for the child, and sends it', async () => {
    const { api } = await open();
    expect(screen.queryByTestId('assent')).toBeNull();
    fireEvent.click(box('scope-research'));
    expect(screen.getByTestId('legal-child_assent')).toBeTruthy();
    readEverything();
    expect(submit().disabled).toBe(true);
    expect(within(screen.getByTestId('lacking')).getByText(ko.missingAssent)).toBeTruthy();
    fireEvent.click(box('assent'));
    expect(submit().disabled).toBe(false);
    fireEvent.click(submit());
    await waitFor(() => expect(api.bodies).toHaveLength(1));
    expect(api.bodies[0]).toMatchObject({ scopes: ['core', 'research'], research_assent: true });
  });
  it('takes the assent back with research', async () => {
    await open();
    fireEvent.click(box('scope-research'));
    fireEvent.click(box('assent'));
    fireEvent.click(box('scope-research'));
    expect(screen.queryByTestId('assent')).toBeNull();
    fireEvent.click(box('scope-research'));
    expect(box('assent').checked).toBe(false);
  });
  it('says in a plain state why the server refused, and keeps what was typed', async () => {
    const api = new FakeApi();
    api.failWith.set('grantConsent c1', new ApiError(409, 'refused', 'not_verified'));
    await open(api);
    readEverything('form-nobody-signed');
    fireEvent.click(submit());
    expect((await screen.findByRole('alert')).textContent).toBe(ko.state_not_verified);
    expect((screen.getByTestId('evidence') as HTMLInputElement).value).toBe('form-nobody-signed');
    expect(box('notice-read').checked).toBe(true);
  });
  it('reads the texts and the list again, and takes back every tick, when the notice or the list changed since they were read', async () => {
    const api = new FakeApi();
    api.failWith.set('grantConsent c1', new ApiError(409, 'refused', 'notice_changed'));
    await open(api);
    readEverything();
    const before = api.calls.filter((call) => call === 'consentView c1').length;
    fireEvent.click(submit());
    await waitFor(() => expect(screen.getByTestId('result').textContent).toBe(ko.state_notice_changed));
    await waitFor(() => expect(api.calls.filter((call) => call === 'consentView c1').length).toBeGreaterThan(before));
    await waitFor(() => expect(box('notice-read').checked).toBe(false));
    expect(box('disclosure-read').checked).toBe(false);
    expect((screen.getByTestId('evidence') as HTMLInputElement).value).toBe('');
    expect(screen.getByTestId('result').getAttribute('role')).toBe('alert');
  });
  it('does the same for a list of companies that changed', async () => {
    const api = new FakeApi();
    api.failWith.set('grantConsent c1', new ApiError(409, 'refused', 'disclosure_changed'));
    await open(api);
    readEverything();
    fireEvent.click(submit());
    await waitFor(() => expect(screen.getByTestId('result').textContent).toBe(ko.state_disclosure_changed));
    await waitFor(() => expect(box('disclosure-read').checked).toBe(false));
  });
  it('does not send twice for two taps', async () => {
    const api = new FakeApi();
    api.delay = 30;
    await open(api);
    readEverything();
    fireEvent.click(submit());
    fireEvent.click(submit());
    await waitFor(() => expect(screen.getByTestId('consent-status').textContent).toBe(ko.consentGivenLine));
    expect(api.calls.filter((call) => call === 'grantConsent c1')).toHaveLength(1);
  });
  it('shows a consent that was withdrawn as such, and asks again as for a first time', async () => {
    const api = new FakeApi();
    api.consent = consentView('revoked');
    await open(api);
    expect(screen.getByTestId('consent-status').textContent).toBe(ko.consentRevokedLine);
    expect(screen.getByTestId('evidence')).toBeTruthy();
    expect(screen.queryByTestId('withdraw')).toBeNull();
  });
  it('shows nothing to consent to for a child whose deletion was asked for', async () => {
    const api = new FakeApi();
    api.consent = consentView('deleted');
    mountApp({ api, hash: '#/children/c1/consent' });
    await waitFor(() => expect(screen.getByTestId('consent-status').textContent).toBe(ko.state_consent_deleted));
    expect(screen.queryByTestId('consent-form')).toBeNull();
  });
});

describe('consent that was given', () => {
  const granted = (overrides = {}) => {
    const api = new FakeApi();
    api.consent = consentView('granted', { consent: { status: 'granted', scopes: ['core'], reconsent_needed: false }, ...overrides });
    return api;
  };

  it('says what was given, and changes it with the same reading of the notice and the companies, but no reference', async () => {
    const api = granted();
    await open(api);
    expect(screen.getByTestId('consent-status').textContent).toBe(ko.consentGivenLine);
    expect(screen.getByTestId('scopes-given').textContent).toContain('시험 제목 consent_core');
    expect(screen.queryByTestId('evidence')).toBeNull();
    expect(submit().textContent).toBe(ko.saveChoices);
    fireEvent.click(box('scope-audio'));
    fireEvent.click(box('notice-read'));
    fireEvent.click(box('disclosure-read'));
    fireEvent.click(submit());
    await waitFor(() => expect(screen.getByTestId('result').textContent).toBe(ko.consentUpdated));
    expect(api.calls).toContain('updateConsent c1');
    expect(api.bodies[0]).toMatchObject({ scopes: ['audio', 'core'], evidence_ref: '', research_assent: false });
  });
  it('starts from the scopes that are given', async () => {
    await open(granted({ consent: { status: 'granted', scopes: ['core', 'audio'], reconsent_needed: false } }));
    expect(box('scope-audio').checked).toBe(true);
    expect(box('scope-research').checked).toBe(false);
  });
  it('says when the list of companies changed and asks to confirm again', async () => {
    await open(granted({ consent: { status: 'granted', scopes: ['core'], reconsent_needed: true }, offer: offer({ processors: [processor('Alpha', 'core'), processor('Moved', 'core')] }) }));
    expect(screen.getByTestId('reconsent').textContent).toBe(ko.reconsentBanner);
    expect(screen.getAllByTestId('processor')).toHaveLength(2);
  });
  it('shows no such banner when nothing changed', async () => {
    await open(granted());
    expect(screen.queryByTestId('reconsent')).toBeNull();
  });
  it('withdraws consent in two steps: the text first, then the confirmation', async () => {
    const api = granted();
    await open(api);
    expect(screen.getByTestId('legal-revocation_info')).toBeTruthy();
    expect(screen.queryByTestId('confirm-withdraw')).toBeNull();
    fireEvent.click(screen.getByTestId('withdraw'));
    expect(api.calls).not.toContain('revokeConsent c1');
    fireEvent.click(screen.getByTestId('confirm-withdraw'));
    await waitFor(() => expect(screen.getByTestId('consent-status').textContent).toBe(ko.consentRevokedLine));
    expect(api.calls).toContain('revokeConsent c1');
    expect(screen.getByTestId('result').textContent).toBe(ko.consentWithdrawn);
  });
  it('does not withdraw when the guardian cancels', async () => {
    const api = granted();
    await open(api);
    fireEvent.click(screen.getByTestId('withdraw'));
    fireEvent.click(screen.getByText(ko.cancel));
    expect(screen.getByTestId('withdraw')).toBeTruthy();
    expect(api.calls).not.toContain('revokeConsent c1');
  });
  it('says what went wrong when the withdrawal is refused', async () => {
    const api = granted();
    api.failWith.set('revokeConsent c1', new ApiError(409, 'refused', 'consent_needed'));
    await open(api);
    fireEvent.click(screen.getByTestId('withdraw'));
    fireEvent.click(screen.getByTestId('confirm-withdraw'));
    expect((await screen.findByRole('alert')).textContent).toBe(ko.state_consent_needed);
  });
  it('is in English when the page is', async () => {
    await open(granted(), 'en');
    expect(screen.getByTestId('consent-status').textContent).toBe(en.consentGivenLine);
    expect(screen.getByTestId('withdraw').textContent).toBe(en.withdrawConsent);
  });
});
