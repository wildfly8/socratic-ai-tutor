// @vitest-environment jsdom
import { cleanup, screen, within } from '@testing-library/react';
import { afterEach, describe, expect, it } from 'vitest';
import { en, ko } from '../../../src/portal/i18n/messages';
import { FakeApi } from '../support/fakes';
import { texts } from '../support/data';
import { mountApp } from '../support/render';

afterEach(cleanup);

describe('the AI notice, kept in the portal', () => {
  it('shows the notice and what is kept about a child, in Korean, each marked as a draft', async () => {
    mountApp({ hash: '#/notice' });
    await screen.findByTestId('notice-screen');
    expect(screen.getByRole('heading', { level: 1 }).textContent).toBe(ko.noticeTitle);
    const notice = screen.getByTestId('legal-ai_notice');
    expect(within(notice).getByText('시험 문단 ai_notice 하나')).toBeTruthy();
    expect(within(notice).getByTestId('draft-badge')).toBeTruthy();
    expect(within(screen.getByTestId('legal-data_minimisation')).getByTestId('draft-badge')).toBeTruthy();
  });
  it('shows the English text in English', async () => {
    mountApp({ hash: '#/notice', locale: 'en' });
    await screen.findByTestId('notice-screen');
    expect(screen.getByText('Test paragraph ai_notice one')).toBeTruthy();
    expect(screen.getByRole('heading', { level: 1 }).textContent).toBe(en.noticeTitle);
  });
  it('marks nothing as a draft when the server says nothing is', async () => {
    const api = new FakeApi();
    api.legal = texts(false);
    mountApp({ api, hash: '#/notice' });
    await screen.findByTestId('notice-screen');
    expect(screen.queryByTestId('draft-badge')).toBeNull();
  });
  it('shows nothing for a text that the server does not have, and does not break', async () => {
    const api = new FakeApi();
    api.legal = texts(true, ['ai_notice']);
    mountApp({ api, hash: '#/notice' });
    await screen.findByTestId('notice-screen');
    expect(screen.queryByTestId('legal-data_minimisation')).toBeNull();
    expect(screen.getByTestId('legal-ai_notice')).toBeTruthy();
  });
  it('goes home', async () => {
    mountApp({ hash: '#/notice' });
    await screen.findByTestId('notice-screen');
    expect(screen.getByText(ko.backToHome).getAttribute('href')).toBe('#/');
  });
});
