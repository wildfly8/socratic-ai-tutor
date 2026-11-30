// @vitest-environment jsdom
import { cleanup, fireEvent, screen, waitFor, within } from '@testing-library/react';
import { afterEach, describe, expect, it } from 'vitest';
import { ApiError } from '../../../src/portal/api/client';
import { en, format, ko } from '../../../src/portal/i18n/messages';
import { FakeApi } from '../support/fakes';
import { mountApp } from '../support/render';

afterEach(cleanup);

const type = (label: string, value: string): void => {
  fireEvent.change(screen.getByLabelText(label), { target: { value } });
};
const saveButton = (): HTMLButtonElement => screen.getByTestId('save-child') as HTMLButtonElement;

describe('adding a child', () => {
  it('asks for a nickname, an age band and interests, and for nothing else', async () => {
    mountApp({ hash: '#/children/new' });
    await screen.findByTestId('child-form');
    expect(screen.getByLabelText(ko.nicknameLabel)).toBeTruthy();
    expect(screen.getAllByRole('radio').map((radio) => radio.getAttribute('value'))).toEqual(['4', '5', '6']);
    expect(screen.getAllByRole('checkbox').map((box) => box.getAttribute('value'))).toEqual(['animals', 'colors', 'music', 'numbers', 'shapes', 'sports', 'stories', 'vehicles']);
    expect(screen.getAllByRole('textbox')).toHaveLength(1);
    expect(screen.getByText(ko.nicknameHint)).toBeTruthy();
    const nickname = screen.getByLabelText(ko.nicknameLabel);
    expect(nickname.getAttribute('maxlength')).toBe('40');
    expect(nickname.getAttribute('autocomplete')).toBe('off');
    expect(nickname.getAttribute('aria-describedby')).toBe('nickname-hint');
  });
  it('names the interests and the ages in the readers language', async () => {
    mountApp({ hash: '#/children/new', locale: 'en' });
    await screen.findByTestId('child-form');
    expect(screen.getByLabelText(en.interest_animals)).toBeTruthy();
    expect(screen.getByLabelText(format(en.childAge, { n: 5 }))).toBeTruthy();
    expect(screen.getByLabelText(en.nicknameLabel)).toBeTruthy();
  });
  it('shows what is kept about a child, from the servers texts and marked as a draft', async () => {
    mountApp({ hash: '#/children/new' });
    const block = await screen.findByTestId('legal-data_minimisation');
    expect(within(block).getByText(/시험 문단 data_minimisation 하나/)).toBeTruthy();
    expect(within(block).getByTestId('draft-badge').textContent).toBe(ko.draftBadge);
  });
  it('cannot be saved before there is a nickname and an age band', async () => {
    mountApp({ hash: '#/children/new' });
    await screen.findByTestId('child-form');
    expect(saveButton().disabled).toBe(true);
    type(ko.nicknameLabel, 'Bori');
    expect(saveButton().disabled).toBe(true); // no age yet
    fireEvent.click(screen.getByLabelText(format(ko.childAge, { n: 5 })));
    expect(saveButton().disabled).toBe(false);
    type(ko.nicknameLabel, '   ');
    expect(saveButton().disabled).toBe(true); // a nickname of blanks is none
  });
  it('sends the nickname, the age band and the interests in the order they were picked, and shows the child afterwards', async () => {
    const { api, location } = mountApp({ hash: '#/children/new' });
    await screen.findByTestId('child-form');
    type(ko.nicknameLabel, 'Dalbit');
    fireEvent.click(screen.getByLabelText(format(ko.childAge, { n: 4 })));
    fireEvent.click(screen.getByLabelText(ko.interest_music));
    fireEvent.click(screen.getByLabelText(ko.interest_animals));
    fireEvent.click(screen.getByLabelText(ko.interest_colors));
    fireEvent.click(screen.getByLabelText(ko.interest_colors)); // picked and dropped again
    fireEvent.click(saveButton());
    await screen.findByTestId('child-page');
    expect(api.bodies).toEqual([{ nickname: 'Dalbit', age_band: 4, interests: ['music', 'animals'] }]);
    expect(location.hash).toBe('#/children/c2');
    expect(screen.getByRole('heading', { level: 1 }).textContent).toBe('Dalbit');
  });
  it('sends what the guardian typed and leaves the trimming and the rules to the server', async () => {
    const { api } = mountApp({ hash: '#/children/new' });
    await screen.findByTestId('child-form');
    type(ko.nicknameLabel, '  Bori  ');
    fireEvent.click(screen.getByLabelText(format(ko.childAge, { n: 6 })));
    fireEvent.click(saveButton());
    await screen.findByTestId('child-page');
    expect(api.bodies).toEqual([{ nickname: '  Bori  ', age_band: 6, interests: [] }]);
  });
  it('says what the server refused in plain words, marks the field, keeps what was typed and lets the guardian go on', async () => {
    const api = new FakeApi();
    api.failWith.set('createChild', new ApiError(422, 'invalid_request', 'nickname_invalid'));
    mountApp({ api, hash: '#/children/new' });
    await screen.findByTestId('child-form');
    type(ko.nicknameLabel, '010-1234-5678');
    fireEvent.click(screen.getByLabelText(format(ko.childAge, { n: 5 })));
    fireEvent.click(saveButton());
    const alert = await screen.findByRole('alert');
    expect(alert.textContent).toBe(ko.state_nickname_invalid);
    expect(screen.getByLabelText(ko.nicknameLabel).getAttribute('aria-invalid')).toBe('true');
    expect((screen.getByLabelText(ko.nicknameLabel) as HTMLInputElement).value).toBe('010-1234-5678');
    expect(screen.getByTestId('child-form')).toBeTruthy();
    api.failWith.clear();
    type(ko.nicknameLabel, 'Bori');
    fireEvent.click(saveButton());
    await screen.findByTestId('child-page');
  });
  it('does not mark the field for a refusal that is about something else', async () => {
    const api = new FakeApi();
    api.failWith.set('createChild', new ApiError(0, 'network', null));
    mountApp({ api, hash: '#/children/new' });
    await screen.findByTestId('child-form');
    type(ko.nicknameLabel, 'Bori');
    fireEvent.click(screen.getByLabelText(format(ko.childAge, { n: 5 })));
    fireEvent.click(saveButton());
    expect((await screen.findByRole('alert')).textContent).toBe(ko.error_network);
    expect(screen.getByLabelText(ko.nicknameLabel).getAttribute('aria-invalid')).toBe('false');
  });
  it('does not send twice for two taps', async () => {
    const api = new FakeApi();
    api.delay = 30;
    mountApp({ api, hash: '#/children/new' });
    await screen.findByTestId('child-form');
    type(ko.nicknameLabel, 'Bori');
    fireEvent.click(screen.getByLabelText(format(ko.childAge, { n: 5 })));
    fireEvent.click(saveButton());
    fireEvent.click(saveButton());
    await screen.findByTestId('child-page');
    expect(api.calls.filter((call) => call === 'createChild')).toHaveLength(1);
  });
});

describe('changing a childs profile', () => {
  const openEditor = async (api = new FakeApi()) => {
    const mounted = mountApp({ api, hash: '#/children/c1' });
    fireEvent.click(await screen.findByTestId('edit-profile'));
    await screen.findByTestId('child-form');
    return mounted;
  };

  it('shows the profile as it is, and nothing can be saved until something changes', async () => {
    await openEditor();
    expect((screen.getByLabelText(ko.nicknameLabel) as HTMLInputElement).value).toBe('Bori');
    expect((screen.getByLabelText(format(ko.childAge, { n: 5 })) as HTMLInputElement).checked).toBe(true);
    expect((screen.getByLabelText(ko.interest_music) as HTMLInputElement).checked).toBe(true);
    expect(saveButton().disabled).toBe(true);
    expect(screen.queryByTestId('legal-data_minimisation')).toBeNull(); // said when a child is added
  });
  it('sends only what was changed: the nickname alone', async () => {
    const { api } = await openEditor();
    type(ko.nicknameLabel, 'Bori2');
    fireEvent.click(saveButton());
    await waitFor(() => expect(screen.queryByTestId('child-form')).toBeNull());
    expect(api.bodies).toEqual([{ nickname: 'Bori2' }]);
    expect(screen.getByRole('heading', { level: 1 }).textContent).toBe('Bori2');
  });
  it('sends only the age band when that is what changed, and only the interests when those are', async () => {
    const first = await openEditor();
    fireEvent.click(screen.getByLabelText(format(ko.childAge, { n: 6 })));
    fireEvent.click(saveButton());
    await waitFor(() => expect(screen.queryByTestId('child-form')).toBeNull());
    expect(first.api.bodies).toEqual([{ age_band: 6 }]);
    cleanup();
    const second = await openEditor();
    fireEvent.click(screen.getByLabelText(ko.interest_music)); // dropped
    fireEvent.click(saveButton());
    await waitFor(() => expect(screen.queryByTestId('child-form')).toBeNull());
    expect(second.api.bodies).toEqual([{ interests: [] }]);
  });
  it('is not a change to type the same nickname with other margins, or to pick the interests again in another order', async () => {
    const api = new FakeApi();
    api.kids[0] = { ...api.kids[0]!, profile: { nickname: 'Bori', age_band: 5, interests: ['music', 'animals'] } };
    await openEditor(api);
    type(ko.nicknameLabel, '  Bori ');
    expect(saveButton().disabled).toBe(true);
    fireEvent.click(screen.getByLabelText(ko.interest_animals));
    fireEvent.click(screen.getByLabelText(ko.interest_animals));
    expect(saveButton().disabled).toBe(true);
  });
  it('closes without a call when the guardian cancels', async () => {
    const { api } = await openEditor();
    type(ko.nicknameLabel, 'Other');
    fireEvent.click(screen.getByText(ko.cancel));
    expect(screen.queryByTestId('child-form')).toBeNull();
    expect(api.calls.some((call) => call.startsWith('updateChild'))).toBe(false);
    expect(screen.getByRole('heading', { level: 1 }).textContent).toBe('Bori');
  });
  it('says what the server refused, and keeps the editor open', async () => {
    const api = new FakeApi();
    api.failWith.set('updateChild c1', new ApiError(422, 'invalid_request', 'interest_not_offered'));
    await openEditor(api);
    fireEvent.click(screen.getByLabelText(ko.interest_sports));
    fireEvent.click(saveButton());
    expect((await screen.findByRole('alert')).textContent).toBe(ko.state_interest_not_offered);
    expect(screen.getByTestId('child-form')).toBeTruthy();
  });
});
