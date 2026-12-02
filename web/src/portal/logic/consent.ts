/**
 * The consent form as a value: what the guardian has chosen and ticked, what the screen may send, and why it may not yet
 * (specs/004-family FR-FAM-2, FR-FAM-8, FR-FAM-9). Pure: the screen shows what this says and sends what `toBody` builds.
 *
 * The disclosure that is sent is exactly the processors that the screen showed for the scopes that are chosen: the server checks that it
 * covers what the registry says those scopes need, so a list that changed since the screen was drawn is refused and read again.
 */

import type { ConsentBody, ConsentOffer, Processor } from '../api/types';

export const CORE = 'core';
export const RESEARCH = 'research';
export const GROUP_SESSION = 'group_session'; // a scope of its own: never implied by `core`, off until the guardian chooses it (FAM-D27)

export interface ConsentForm {
  scopes: readonly string[]; // the chosen scopes, `core` always among them
  noticeRead: boolean;
  disclosureRead: boolean;
  assent: boolean; // the child's assent to research, given and asked for
  evidenceRef: string; // the reference on the signed form (a grant needs it, an update does not)
}

export type Mode = 'grant' | 'update';
export type Missing = 'notice' | 'disclosure' | 'assent' | 'form';

/** The scopes in the order that the screen shows them: the lesson itself first, then the others as the offer lists them. */
export function scopeOrder(scopes: readonly string[]): string[] {
  return [...scopes.filter((scope) => scope === CORE), ...scopes.filter((scope) => scope !== CORE)];
}

/** A fresh form: the scopes that are already given (an update starts from them), `core` only for a grant, nothing ticked. */
export function initialForm(given: readonly string[] = []): ConsentForm {
  const scopes = [CORE, ...given.filter((scope) => scope !== CORE)];
  return { scopes, noticeRead: false, disclosureRead: false, assent: false, evidenceRef: '' };
}

/** Chooses or drops a scope. `core` is the lesson itself and cannot be dropped; dropping research takes the child's assent with it; and
 *  whatever the guardian ticked about the list of companies is ticked again, because the list is another one. */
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

export function missing(form: ConsentForm, mode: Mode): Missing[] {
  const found: Missing[] = [];
  if (!form.noticeRead) found.push('notice');
  if (!form.disclosureRead) found.push('disclosure');
  if (form.scopes.includes(RESEARCH) && !form.assent) found.push('assent');
  if (mode === 'grant' && form.evidenceRef.trim() === '') found.push('form');
  return found;
}

/** What to send, or null while something is missing. The scopes are in the order of the offer's list, so that the same choice is the same body. */
export function toBody(form: ConsentForm, offer: ConsentOffer, mode: Mode): ConsentBody | null {
  if (missing(form, mode).length > 0) return null;
  const scopes = offer.scopes.filter((scope) => form.scopes.includes(scope));
  return {
    scopes,
    accepted_disclosure: shownProcessors(offer, scopes).map((processor) => processor.entry_hash),
    ai_notice_version: offer.ai_notice_version,
    evidence_ref: mode === 'grant' ? form.evidenceRef.trim() : '',
    research_assent: scopes.includes(RESEARCH) && form.assent,
  };
}
