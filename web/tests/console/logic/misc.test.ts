import { describe, expect, it } from 'vitest';
import { ApiError } from '../../../src/console/api/client';
import { backoffMs } from '../../../src/console/logic/backoff';
import { isNotFound, isSignedOut, messageKeyFor } from '../../../src/console/logic/errors';
import { clock, pacificTime, secondsSince } from '../../../src/console/logic/time';
import { classOfHash, hashOfClass } from '../../../src/console/location';
import { MESSAGE_KEYS } from '../../../src/console/i18n/messages';
import { DecodeError } from '../../../src/console/api/decode';

describe('time', () => {
  it('shows a duration as minutes and seconds, never negative', () => {
    expect(clock(0)).toBe('0:00');
    expect(clock(9)).toBe('0:09');
    expect(clock(69)).toBe('1:09');
    expect(clock(600)).toBe('10:00');
    expect(clock(3599.9)).toBe('59:59');
    expect(clock(-5)).toBe('0:00');
  });
  it('shows a moment in Pacific time whatever the offset it came with', () => {
    expect(pacificTime('2026-12-02T10:41:00-08:00', 'en')).toBe('10:41:00 AM');
    expect(pacificTime('2026-12-02T18:41:00Z', 'en')).toBe('10:41:00 AM');
    expect(pacificTime('2026-12-02T13:41:00-05:00', 'en')).toBe('10:41:00 AM');
    expect(pacificTime('2026-12-02T18:41:00Z', 'ko')).toMatch(/오전 10:41:00/);
    expect(pacificTime('2026-07-02T18:41:00Z', 'en')).toBe('11:41:00 AM'); // summer: PDT
    expect(pacificTime('nope', 'en')).toBe('');
  });
  it('counts whole seconds since, never negative', () => {
    expect(secondsSince(1000, 3999)).toBe(2);
    expect(secondsSince(5000, 1000)).toBe(0);
  });
});
describe('the wait before the next attempt', () => {
  it('doubles from a second to a ceiling', () => {
    expect([0, 1, 2, 3, 4, 5, 6, 50].map(backoffMs)).toEqual([1000, 2000, 4000, 8000, 15000, 15000, 15000, 15000]);
    expect(backoffMs(-1)).toBe(1000);
  });
});
describe('errors in words', () => {
  it('finds the words for a code of the server, with the dashes of the contract', () => {
    expect(messageKeyFor(new ApiError(409, 'not-invitable'))).toBe('error_not_invitable');
    expect(messageKeyFor(new ApiError(409, 'no-acknowledgement'))).toBe('error_no_acknowledgement');
    expect(messageKeyFor(new ApiError(409, 'class-ended'))).toBe('error_class_ended');
    expect(messageKeyFor(new ApiError(409, 'stale'))).toBe('error_stale');
    expect(messageKeyFor(new ApiError(0, 'network'))).toBe('error_network');
    expect(messageKeyFor(new ApiError(403, 'csrf'))).toBe('error_csrf');
  });
  it('has words for every code of the closed lists', () => {
    for (const code of ['unauthenticated', 'forbidden_origin', 'csrf', 'payload_too_large', 'unsupported_media_type', 'invalid_request', 'idempotency_key_required', 'not_found', 'method_not_allowed', 'unavailable', 'internal', 'not-invitable', 'no-acknowledgement', 'class-ended', 'stale']) {
      expect(messageKeyFor(new ApiError(400, code)), code).not.toBe('error_unknown');
    }
    for (const key of MESSAGE_KEYS) if (key.startsWith('error_')) expect(key).toMatch(/^error_[a-z_]+$/);
  });
  it('says unknown for what it does not know and for what is not an API error', () => {
    expect(messageKeyFor(new ApiError(400, 'strange'))).toBe('error_unknown');
    expect(messageKeyFor(new Error('x'))).toBe('error_unknown');
    expect(messageKeyFor(new DecodeError('x'))).toBe('error_unknown');
  });
  it('tells a gone session and a missing class', () => {
    expect(isSignedOut(new ApiError(401, 'unauthenticated'))).toBe(true);
    expect(isSignedOut(new ApiError(404, 'x'))).toBe(false);
    expect(isSignedOut(new Error('x'))).toBe(false);
    expect(isNotFound(new ApiError(404, 'not_found'))).toBe(true);
    expect(isNotFound(new ApiError(401, 'x'))).toBe(false);
  });
});
describe('the address', () => {
  it('names a class by its fragment', () => {
    expect(classOfHash('#/classes/class-1')).toBe('class-1');
    expect(classOfHash('')).toBeNull();
    expect(classOfHash('#/')).toBeNull();
    expect(classOfHash('#/classes/')).toBeNull();
    expect(classOfHash('#/classes/a b')).toBeNull();
    expect(classOfHash('#/classes/a/b')).toBeNull();
    expect(classOfHash('x#/classes/a')).toBeNull();
    expect(classOfHash(hashOfClass('c.1:2_3'))).toBe('c.1:2_3');
  });
});
