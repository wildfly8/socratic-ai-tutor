/**
 * The consent form as a value: what the account holder has chosen and ticked, what the screen may send, and why it may not yet
 * (specs/004-family FR-FAM-2, FR-FAM-8, FR-FAM-9, FAM-D5). Pure: the screen shows what this says and sends what `toBody` builds.
 *
 * Two kinds of person give consent. A **guardian** gives it for a minor: with the reference that the verification asks for, and, for
 * `research`, with the minor's own assent confirmed. An **adult** gives it for themself, in their own signed-in session: the server
 * takes the evidence from the session and nothing is typed, and their consent is the assent.
 *
 * The disclosure that is sent is exactly the processors that the screen showed for the scopes that are chosen: the server checks that it
 * covers what the registry says those scopes need, so a list that changed since the screen was drawn is refused and read again.
 */

import type { ConsentBody, ConsentOffer, Processor, Subject } from '../api/types';

export const CORE = 'core';
export const RESEARCH = 'research';

export type Holder = 'guardian' | 'adult';

/** Who gives the consent for a subject: a guardian for one of their learners, the adult for their own account. */
export const holderOf = (subject: Subject): Holder => (subject.kind === 'learner' ? 'guardian' : 'adult');

export interface ConsentForm {
  scopes: readonly string[]; // the chosen scopes, `core` always among them
  noticeRead: boolean;
  disclosureRead: boolean;
  assent: boolean; // a minor's assent to research, asked for and given (a guardian's form only)
  evidenceRef: string; // the reference that the guardian's verification asks for (a grant needs it, an update does not)
}

export type Mode = 'grant' | 'update';
export type Missing = 'notice' | 'disclosure' | 'assent' | 'verification';

/** The scopes in the order that the screen shows them: the session itself first, then the others as the offer lists them. */
export function scopeOrder(scopes: readonly string[]): string[] {
  return [...scopes.filter((scope) => scope === CORE), ...scopes.filter((scope) => scope !== CORE)];
}

/** A fresh form: the scopes that are already given (an update starts from them), `core` only for a grant, nothing ticked. */
export function initialForm(given: readonly string[] = []): ConsentForm {
  const scopes = [CORE, ...given.filter((scope) => scope !== CORE)];
  return { scopes, noticeRead: false, disclosureRead: false, assent: false, evidenceRef: '' };
}

/** Chooses or drops a scope. `core` is the session itself and cannot be dropped; dropping research takes the assent with it; and
 *  whatever was ticked about the list of companies is ticked again, because the list is another one. */
export function setScope(form: ConsentForm, scope: string, on: boolean): ConsentForm {
  if (scope === CORE) return form;
  const has = form.scopes.includes(scope);
  if (on === has) return form;
  const scopes = on ? [...form.scopes, scope] : form.scopes.filter((item) => item !== scope);
  return { ...form, scopes, disclosureRead: false, assent: scope === RESEARCH && !on ? false : form.assent };
}

/** The processors that the chosen scopes need, in the order of the offer. */
export function shownProcessors(offer: ConsentOffer, scopes: readonly string[]): Processor[] {
  return offer.processors.filter((processor) => processor.scopes.some((scope) => scopes.includes(scope)));
}

export function missing(form: ConsentForm, mode: Mode, holder: Holder): Missing[] {
  const found: Missing[] = [];
  if (!form.noticeRead) found.push('notice');
  if (!form.disclosureRead) found.push('disclosure');
  if (holder === 'guardian' && form.scopes.includes(RESEARCH) && !form.assent) found.push('assent');
  if (holder === 'guardian' && mode === 'grant' && form.evidenceRef.trim() === '') found.push('verification');
  return found;
}

/** What to send, or null while something is missing. The scopes are in the order of the offer's list, so that the same choice is the same body. */
export function toBody(form: ConsentForm, offer: ConsentOffer, mode: Mode, holder: Holder): ConsentBody | null {
  if (missing(form, mode, holder).length > 0) return null;
  const scopes = offer.scopes.filter((scope) => form.scopes.includes(scope));
  return {
    scopes,
    accepted_disclosure: shownProcessors(offer, scopes).map((processor) => processor.entry_hash),
    ai_notice_version: offer.ai_notice_version,
    evidence_ref: holder === 'guardian' && mode === 'grant' ? form.evidenceRef.trim() : '',
    research_assent: holder === 'guardian' && scopes.includes(RESEARCH) && form.assent,
  };
}
