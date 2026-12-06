/**
 * What a person declares when they enrol, as a value (specs/004-family FR-FAM-1, FAM-D34): an age band, a country and a time zone, a
 * nickname and, for the person who is signing up, the contact for safety notices. Never a birth date, never a name. The server decides
 * what is admitted and what is refused; this says in advance what the form still lacks and builds the bodies.
 *
 * A declared age under 13 is refused (the tutor is not for them): the form then asks for nothing and sends nothing.
 */

import type { AdultEnrolment, HouseholdEnrolment, NewMinor } from '../api/types';

export type Declared = 'under-13' | 'minor' | 'adult';

export const CHANNELS = ['email', 'sms'] as const;
export type Channel = (typeof CHANNELS)[number];

export interface SignUpForm {
  declared: Declared | null;
  jurisdiction: string;
  timeZone: string;
  nickname: string;
  channel: Channel | '';
  contact: string;
}

export const emptySignUp = (timeZone = ''): SignUpForm => ({ declared: null, jurisdiction: '', timeZone, nickname: '', channel: '', contact: '' });

const text = (value: string): string => value.trim();
const zone = (timeZone: string): { time_zone?: string } => (text(timeZone) === '' ? {} : { time_zone: text(timeZone) });

/** Whether the form holds everything its declaration needs: the person who is under 13 never does. */
export function signUpReady(form: SignUpForm): boolean {
  if (form.declared === null || form.declared === 'under-13') return false;
  return text(form.jurisdiction) !== '' && text(form.nickname) !== '' && form.channel !== '' && text(form.contact) !== '';
}

export function adultBody(form: SignUpForm): AdultEnrolment | null {
  if (form.declared !== 'adult' || !signUpReady(form) || form.channel === '') return null;
  return { age_band: 'adult', jurisdiction: text(form.jurisdiction), ...zone(form.timeZone), nickname: text(form.nickname), channel: form.channel, contact: text(form.contact) };
}

export function householdBody(form: SignUpForm): HouseholdEnrolment | null {
  if (form.declared !== 'minor' || !signUpReady(form) || form.channel === '') return null;
  return { age_band: 'minor', jurisdiction: text(form.jurisdiction), ...zone(form.timeZone), nickname: text(form.nickname), channel: form.channel, guardian_contact: text(form.contact) };
}

/** A guardian adds one more minor: the same declaration, and no contact (their own is on the account). */
export function newMinorBody(jurisdiction: string, timeZone: string, nickname: string): NewMinor | null {
  if (text(jurisdiction) === '' || text(nickname) === '') return null;
  return { age_band: 'minor', jurisdiction: text(jurisdiction), ...zone(timeZone), nickname: text(nickname) };
}
