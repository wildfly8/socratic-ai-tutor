import { describe, expect, it } from 'vitest';
import { ApiError } from '../../../src/portal/api/client';
import { DecodeError } from '../../../src/portal/api/decode';
import { MESSAGE_KEYS } from '../../../src/portal/i18n/messages';
import { isNotFound, isSignedOut, messageKeyFor } from '../../../src/portal/logic/errors';
import { interestLabel } from '../../../src/portal/logic/interests';
import { en, ko } from '../../../src/portal/i18n/messages';

describe('the words for an answer that was refused', () => {
  it('is the plain state when the answer names one', () => {
    expect(messageKeyFor(new ApiError(409, 'refused', 'consent_needed'))).toBe('state_consent_needed');
    expect(messageKeyFor(new ApiError(409, 'lesson_not_started', 'daily_limit_reached'))).toBe('state_daily_limit_reached');
    expect(messageKeyFor(new ApiError(422, 'invalid_request', 'nickname_invalid'))).toBe('state_nickname_invalid');
    expect(messageKeyFor(new ApiError(409, 'refused', 'confirmation_mismatch'))).toBe('state_confirmation_mismatch');
  });
  it('is the one for the code when there is no detail or the detail is not one the catalog has words for', () => {
    expect(messageKeyFor(new ApiError(401, 'unauthenticated', null))).toBe('error_unauthenticated');
    expect(messageKeyFor(new ApiError(404, 'not_found', null))).toBe('error_not_found');
    expect(messageKeyFor(new ApiError(503, 'lessons_unavailable', null))).toBe('error_lessons_unavailable');
    expect(messageKeyFor(new ApiError(0, 'network', null))).toBe('error_network');
    expect(messageKeyFor(new ApiError(403, 'csrf', null))).toBe('error_csrf');
    expect(messageKeyFor(new ApiError(409, 'refused', 'something_new'))).toBe('error_refused');
    expect(messageKeyFor(new ApiError(413, 'payload_too_large', null))).toBe('error_payload_too_large');
  });
  it('is the unknown for a code that nothing has words for', () => {
    expect(messageKeyFor(new ApiError(418, 'teapot', null))).toBe('error_unknown');
    expect(messageKeyFor(new ApiError(500, 'a'.repeat(50), 'b'.repeat(50)))).toBe('error_unknown');
  });
  it('is the one for an answer that was not understood, and the unknown for anything that is not an answer', () => {
    expect(messageKeyFor(new DecodeError('answer.child_id'))).toBe('decodeFailed');
    expect(messageKeyFor(new Error('boom'))).toBe('error_unknown');
    expect(messageKeyFor('text')).toBe('error_unknown');
    expect(messageKeyFor(null)).toBe('error_unknown');
  });
  it('never takes a detail that is only a catalog key in disguise: only the states are reached through a detail', () => {
    expect(messageKeyFor(new ApiError(409, 'refused', 'appName'))).toBe('error_refused');
    expect(messageKeyFor(new ApiError(409, 'refused', '../state_consent_needed'))).toBe('error_refused');
  });
  it('has words in both languages for every code and state that the server can say', () => {
    const codes = ['network', 'server_error', 'unauthenticated', 'not_found', 'csrf', 'forbidden_origin', 'payload_too_large', 'lessons_unavailable', 'invalid_request', 'refused', 'lesson_not_started', 'sign_in_failed'];
    const states = ['consent_needed', 'safety_notice_pending', 'lesson_running', 'daily_limit_reached', 'no_lesson_running', 'scope_not_offered', 'notice_changed', 'research_assent_required', 'not_verified', 'consent_deleted', 'consent_already_granted', 'core_scope_required', 'disclosure_changed', 'age_band_not_supported', 'interest_not_offered', 'limit_out_of_range', 'no_such_notice', 'invalid_request', 'unavailable', 'confirmation_mismatch', 'confirmation_expired', 'nothing_to_change', 'nickname_invalid', 'age_band_invalid', 'interests_invalid', 'minutes_invalid', 'language_invalid', 'proof_invalid'];
    for (const code of codes) expect(MESSAGE_KEYS, code).toContain(`error_${code}`);
    for (const state of states) expect(MESSAGE_KEYS, state).toContain(`state_${state}`);
  });
});

describe('whether the session is over', () => {
  it('is when the server says unauthenticated, and only then', () => {
    expect(isSignedOut(new ApiError(401, 'unauthenticated', null))).toBe(true);
    expect(isSignedOut(new ApiError(401, 'sign_in_failed', null))).toBe(true);
    expect(isSignedOut(new ApiError(403, 'csrf', null))).toBe(false);
    expect(isSignedOut(new ApiError(0, 'network', null))).toBe(false);
    expect(isSignedOut(new Error('401'))).toBe(false);
    expect(isSignedOut(undefined)).toBe(false);
  });
});

describe('whether asking again would help', () => {
  it('is not for a thing that is not there, and is for the rest', () => {
    expect(isNotFound(new ApiError(404, 'not_found', null))).toBe(true);
    expect(isNotFound(new ApiError(404, 'unknown', null))).toBe(true);
    for (const error of [new ApiError(403, 'csrf', null), new ApiError(503, 'lessons_unavailable', null), new ApiError(0, 'network', null), new Error('404'), null]) {
      expect(isNotFound(error)).toBe(false);
    }
  });
});

describe('the words for an interest', () => {
  it('are the catalogs, in the readers language', () => {
    expect(interestLabel(ko, 'animals')).toBe('동물');
    expect(interestLabel(en, 'animals')).toBe('Animals');
    expect(interestLabel(ko, 'vehicles')).toBe('탈것');
  });
  it('is the interest itself where the catalog has no words for it, and never another catalog entry', () => {
    expect(interestLabel(en, 'fishing')).toBe('fishing');
    expect(interestLabel(en, 'appName')).toBe('appName');
    expect(interestLabel(ko, '')).toBe('');
  });
});
