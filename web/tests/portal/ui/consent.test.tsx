// @vitest-environment jsdom
import { cleanup, fireEvent, screen, waitFor, within } from '@testing-library/react';
import { afterEach, describe, expect, it } from 'vitest';
import { ApiError } from '../../../src/portal/api/client';
import { t } from '../../../src/portal/i18n/messages';
import { OFFER_VERSION, adultMe, consentView, offer, processor, texts } from '../support/data';
import { FakeApi } from '../support/fakes';
import { mountApp } from '../support/render';

afterEach(cleanup);

const open = async (api = new FakeApi()) => {
  const mounted = mountApp({ api, hash: '#/learners/c1/consent' });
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
    expect(screen.getByTestId('consent-status').textContent).toBe(t.consentNoneLine);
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
    expect(screen.getByLabelText('Test title consent_core')).toBeTruthy();
    expect(screen.getByLabelText('Test title consent_audio')).toBeTruthy();
    for (const id of ['ai_notice', 'consent_intro_guardian', 'consent_core', 'consent_audio', 'consent_research', 'disclosure_intro', 'verification_help']) {
      const block = screen.getByTestId(`legal-${id}`);
      expect(block.getAttribute('data-draft'), id).toBe('true');
      expect(within(block).getByTestId('draft-badge').textContent, id).toBe(t.draftBadge);
    }
  });
  it('shows no draft mark on a text that the server says is approved', async () => {
    const api = new FakeApi();
    api.legal = texts(false);
    await open(api);
    expect(screen.queryByTestId('draft-badge')).toBeNull();
    expect(screen.getByTestId('legal-ai_notice').getAttribute('data-draft')).toBe('false');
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
    expect(card.textContent).toContain('region-c');
    expect(card.textContent).toContain('purpose of Alpha');
    expect(card.textContent).toContain('transcripts, audio');
    expect(within(card).getByTestId('retention').textContent).toBe('deleted after 30 days');
    expect(within(card).getAllByRole('definition').every((definition) => definition.getAttribute('lang') === 'en')).toBe(true); // the registry is English
  });
  it('cannot be sent until the notice and the companies are read and the reference is written, and says what is missing', async () => {
    await open();
    expect(submit().disabled).toBe(true);
    const lacking = (): string[] => Array.from(screen.getByTestId('lacking').querySelectorAll('li')).map((item) => item.textContent ?? '');
    expect(lacking()).toEqual([t.missingNotice, t.missingDisclosure, t.missingVerification]);
    fireEvent.click(box('notice-read'));
    expect(lacking()).toEqual([t.missingDisclosure, t.missingVerification]);
    fireEvent.click(box('disclosure-read'));
    expect(lacking()).toEqual([t.missingVerification]);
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
    await waitFor(() => expect(screen.getByTestId('consent-status').textContent).toBe(t.consentGivenLine));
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
    expect(screen.getByTestId('result').textContent).toBe(t.consentRecorded);
  });
  it('asks for the learner’s assent when research is chosen, shows the text for the learner, and sends it', async () => {
    const { api } = await open();
    expect(screen.queryByTestId('assent')).toBeNull();
    fireEvent.click(box('scope-research'));
    expect(screen.getByTestId('legal-minor_assent')).toBeTruthy();
    readEverything();
    expect(submit().disabled).toBe(true);
    expect(within(screen.getByTestId('lacking')).getByText(t.missingAssent)).toBeTruthy();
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
    expect((await screen.findByRole('alert')).textContent).toBe(t.state_not_verified);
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
    await waitFor(() => expect(screen.getByTestId('result').textContent).toBe(t.state_notice_changed));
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
    await waitFor(() => expect(screen.getByTestId('result').textContent).toBe(t.state_disclosure_changed));
    await waitFor(() => expect(box('disclosure-read').checked).toBe(false));
  });
  it('does not send twice for two taps', async () => {
    const api = new FakeApi();
    api.delay = 30;
    await open(api);
    readEverything();
    fireEvent.click(submit());
    fireEvent.click(submit());
    await waitFor(() => expect(screen.getByTestId('consent-status').textContent).toBe(t.consentGivenLine));
    expect(api.calls.filter((call) => call === 'grantConsent c1')).toHaveLength(1);
  });
  it('shows a consent that was withdrawn as such, and asks again as for a first time', async () => {
    const api = new FakeApi();
    api.consent = consentView('revoked');
    await open(api);
    expect(screen.getByTestId('consent-status').textContent).toBe(t.consentRevokedLine);
    expect(screen.getByTestId('evidence')).toBeTruthy();
    expect(screen.queryByTestId('withdraw')).toBeNull();
  });
  it('shows nothing to consent to for a learner whose deletion was asked for', async () => {
    const api = new FakeApi();
    api.consent = consentView('deleted');
    mountApp({ api, hash: '#/learners/c1/consent' });
    await waitFor(() => expect(screen.getByTestId('consent-status').textContent).toBe(t.state_consent_deleted));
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
    expect(screen.getByTestId('consent-status').textContent).toBe(t.consentGivenLine);
    expect(screen.getByTestId('scopes-given').textContent).toContain('Test title consent_core');
    expect(screen.queryByTestId('evidence')).toBeNull();
    expect(submit().textContent).toBe(t.saveChoices);
    fireEvent.click(box('scope-audio'));
    fireEvent.click(box('notice-read'));
    fireEvent.click(box('disclosure-read'));
    fireEvent.click(submit());
    await waitFor(() => expect(screen.getByTestId('result').textContent).toBe(t.consentUpdated));
    expect(api.calls).toContain('updateConsent c1');
    expect(api.bodies[0]).toMatchObject({ scopes: ['audio', 'core'], evidence_ref: '', research_assent: false });
  });
  it('starts from the scopes that are given', async () => {
    await open(granted({ consent: { status: 'granted', scopes: ['core', 'audio'], reconsent_needed: false } }));
    expect(box('scope-audio').checked).toBe(true);
    expect(box('scope-research').checked).toBe(false);
  });
  it('says when the list of companies changed and asks to confirm again', async () => {
    await open(granted({ consent: { status: 'granted', scopes: ['core'], reconsent_needed: true }, offer: offer({ processors: [processor('Alpha', '', 'core'), processor('Moved', '', 'core')] }) }));
    expect(screen.getByTestId('reconsent').textContent).toBe(t.reconsentBanner);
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
    await waitFor(() => expect(screen.getByTestId('consent-status').textContent).toBe(t.consentRevokedLine));
    expect(api.calls).toContain('revokeConsent c1');
    expect(screen.getByTestId('result').textContent).toBe(t.consentWithdrawn);
  });
  it('does not withdraw when the guardian cancels', async () => {
    const api = granted();
    await open(api);
    fireEvent.click(screen.getByTestId('withdraw'));
    fireEvent.click(screen.getByText(t.cancel));
    expect(screen.getByTestId('withdraw')).toBeTruthy();
    expect(api.calls).not.toContain('revokeConsent c1');
  });
  it('says what went wrong when the withdrawal is refused', async () => {
    const api = granted();
    api.failWith.set('revokeConsent c1', new ApiError(409, 'refused', 'consent_needed'));
    await open(api);
    fireEvent.click(screen.getByTestId('withdraw'));
    fireEvent.click(screen.getByTestId('confirm-withdraw'));
    expect((await screen.findByRole('alert')).textContent).toBe(t.state_consent_needed);
  });
});

describe('retention', () => {
  it('shows how long each company keeps what it receives, and says so when the registry states none', async () => {
    await open();
    const [first, second] = screen.getAllByTestId('processor');
    expect(within(first!).getByTestId('retention').textContent).toBe('deleted after 30 days');
    expect(within(second!).getByTestId('retention').textContent).toBe(t.retentionNotStated);
  });
});

describe('an adults own consent', () => {
  const adultApi = (): FakeApi => {
    const api = new FakeApi();
    api.identity = adultMe();
    return api;
  };
  const openOwn = async (api: FakeApi) => {
    mountApp({ api, hash: '#/me/consent' });
    await screen.findByTestId('consent-form');
  };
  it('uses the adult text, asks for no reference and no assent, and sends the grant for the adults own account', async () => {
    const api = adultApi();
    await openOwn(api);
    expect(screen.getByTestId('legal-consent_intro_adult')).toBeTruthy();
    expect(screen.queryByTestId('legal-consent_intro_guardian')).toBeNull();
    expect(screen.queryByTestId('evidence')).toBeNull();
    fireEvent.click(box('scope-research'));
    expect(screen.queryByTestId('assent')).toBeNull();
    fireEvent.click(box('notice-read'));
    fireEvent.click(box('disclosure-read'));
    expect(submit().disabled).toBe(false);
    fireEvent.click(submit());
    await waitFor(() => expect(api.calls).toContain('grantConsent self'));
    expect(api.bodies[0]).toMatchObject({ scopes: ['core', 'research'], evidence_ref: '', research_assent: false });
  });
});
