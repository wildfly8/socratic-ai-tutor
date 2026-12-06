import fc from 'fast-check';
import { describe, expect, it } from 'vitest';
import type { ConsentOffer, Processor } from '../../../src/portal/api/types';
import { CORE, RESEARCH, holderOf, initialForm, missing, scopeOrder, setScope, shownProcessors, toBody, type ConsentForm } from '../../../src/portal/logic/consent';

const processor = (name: string, ...scopes: string[]): Processor => ({
  entry_hash: `hash-${name}`,
  processor: name,
  legal_entity: `${name} Ltd`,
  retention: '',
  region: 'kr',
  purpose: 'purpose',
  data_categories: ['a', 'b'],
  scopes,
});
const OFFER: ConsentOffer = {
  ai_notice_version: 'ai-notice-draft-0123456789ab',
  scopes: ['audio', 'core', 'research'],
  processors: [processor('speech', 'core'), processor('model', 'core'), processor('review', 'audio'), processor('study', 'research'), processor('both', 'audio', 'research')],
};
const ticked = (form: ConsentForm): ConsentForm => ({ ...form, noticeRead: true, disclosureRead: true, evidenceRef: 'form-1' });

describe('the form that gives consent', () => {
  it('starts with the lesson chosen and nothing ticked', () => {
    expect(initialForm()).toEqual({ scopes: ['core'], noticeRead: false, disclosureRead: false, assent: false, evidenceRef: '' });
  });
  it('starts an update from what is given, the lesson first, and nothing ticked', () => {
    expect(initialForm(['audio', 'core'])).toEqual({ scopes: ['core', 'audio'], noticeRead: false, disclosureRead: false, assent: false, evidenceRef: '' });
    expect(initialForm(['research']).scopes).toEqual(['core', 'research']);
  });
  it('puts the lesson first in the order the screen shows the scopes', () => {
    expect(scopeOrder(['audio', 'core', 'research'])).toEqual(['core', 'audio', 'research']);
    expect(scopeOrder(['research', 'audio'])).toEqual(['research', 'audio']);
    expect(scopeOrder([])).toEqual([]);
  });
});

describe('choosing scopes', () => {
  it('adds and drops an optional scope', () => {
    const form = setScope(initialForm(), 'audio', true);
    expect(form.scopes).toEqual(['core', 'audio']);
    expect(setScope(form, 'audio', false).scopes).toEqual(['core']);
  });
  it('never drops the lesson, whatever is asked', () => {
    const form = initialForm(['audio']);
    expect(setScope(form, CORE, false)).toBe(form);
    expect(setScope(form, CORE, true)).toBe(form);
  });
  it('changes nothing when the scope is already as asked', () => {
    const form = initialForm(['audio']);
    expect(setScope(form, 'audio', true)).toBe(form);
    expect(setScope(form, 'research', false)).toBe(form);
  });
  it('asks the account holder to read the list of companies again when the scopes change, because the list is another one', () => {
    const read = { ...initialForm(), disclosureRead: true };
    expect(setScope(read, 'audio', true).disclosureRead).toBe(false);
    expect(setScope({ ...read, scopes: ['core', 'audio'] }, 'audio', false).disclosureRead).toBe(false);
    expect(setScope(read, CORE, true).disclosureRead).toBe(true); // nothing changed: nothing to read again
  });
  it('takes the minors assent away with research, and only with research', () => {
    const assented = { ...initialForm(['research', 'audio']), assent: true };
    expect(setScope(assented, 'research', false).assent).toBe(false);
    expect(setScope(assented, 'audio', false).assent).toBe(true);
    expect(setScope(assented, 'audio', false).scopes).toEqual(['core', 'research']);
  });
  it('keeps the notice, the reference and the assent as they were when another scope changes', () => {
    const form = { ...initialForm(), noticeRead: true, evidenceRef: 'form-1' };
    const after = setScope(form, 'audio', true);
    expect([after.noticeRead, after.evidenceRef]).toEqual([true, 'form-1']);
  });
});

describe('the processors that the chosen scopes need', () => {
  it('shows those that serve a chosen scope, in the order of the offer, each once', () => {
    expect(shownProcessors(OFFER, ['core']).map((p) => p.processor)).toEqual(['speech', 'model']);
    expect(shownProcessors(OFFER, ['core', 'audio']).map((p) => p.processor)).toEqual(['speech', 'model', 'review', 'both']);
    expect(shownProcessors(OFFER, ['core', 'audio', 'research']).map((p) => p.processor)).toEqual(['speech', 'model', 'review', 'study', 'both']);
    expect(shownProcessors(OFFER, ['research']).map((p) => p.processor)).toEqual(['study', 'both']);
  });
  it('shows none for no scope and none for a scope no company serves', () => {
    expect(shownProcessors(OFFER, [])).toEqual([]);
    expect(shownProcessors(OFFER, ['vision'])).toEqual([]);
  });
});

describe('what is missing before the form may be sent', () => {
  it('lists what a grant lacks, in the order of the screen', () => {
    expect(missing(initialForm(), 'grant', 'guardian')).toEqual(['notice', 'disclosure', 'verification']);
    expect(missing({ ...initialForm(['research']) }, 'grant', 'guardian')).toEqual(['notice', 'disclosure', 'assent', 'verification']);
  });
  it('asks no reference of an update', () => {
    expect(missing(initialForm(), 'update', 'guardian')).toEqual(['notice', 'disclosure']);
    expect(missing({ ...initialForm(), noticeRead: true, disclosureRead: true }, 'update', 'guardian')).toEqual([]);
  });
  it('is satisfied when everything is ticked and the reference is written', () => {
    expect(missing(ticked(initialForm()), 'grant', 'guardian')).toEqual([]);
    expect(missing(ticked(initialForm(['research'])), 'grant', 'guardian')).toEqual(['assent']);
    expect(missing({ ...ticked(initialForm(['research'])), assent: true }, 'grant', 'guardian')).toEqual([]);
  });
  it('takes a reference of only blanks for none', () => {
    for (const blank of ['', ' ', '\t', '\n  ']) expect(missing({ ...ticked(initialForm()), evidenceRef: blank }, 'grant', 'guardian'), JSON.stringify(blank)).toEqual(['verification']);
  });
  it('asks for the assent only when research is chosen', () => {
    expect(missing(ticked(initialForm(['audio'])), 'grant', 'guardian')).toEqual([]);
    expect(missing(ticked(initialForm(['research'])), 'update', 'guardian')).toEqual(['assent']);
  });
});

describe('what is sent', () => {
  it('is nothing while something is missing', () => {
    expect(toBody(initialForm(), OFFER, 'grant', 'guardian')).toBeNull();
    expect(toBody({ ...ticked(initialForm()), noticeRead: false }, OFFER, 'grant', 'guardian')).toBeNull();
    expect(toBody({ ...ticked(initialForm()), disclosureRead: false }, OFFER, 'grant', 'guardian')).toBeNull();
    expect(toBody({ ...ticked(initialForm()), evidenceRef: ' ' }, OFFER, 'grant', 'guardian')).toBeNull();
    expect(toBody(ticked(initialForm(['research'])), OFFER, 'grant', 'guardian')).toBeNull();
  });
  it('is the lesson alone, with exactly the companies that were shown for it, the notice that was read and the reference, trimmed', () => {
    expect(toBody({ ...ticked(initialForm()), evidenceRef: '  form-1  ' }, OFFER, 'grant', 'guardian')).toEqual({
      scopes: ['core'],
      accepted_disclosure: ['hash-speech', 'hash-model'],
      ai_notice_version: 'ai-notice-draft-0123456789ab',
      evidence_ref: 'form-1',
      research_assent: false,
    });
  });
  it('lists the scopes in the order of the offer and the companies of every chosen one', () => {
    const body = toBody({ ...ticked(initialForm(['research', 'audio'])), assent: true }, OFFER, 'grant', 'guardian');
    expect(body).toEqual({
      scopes: ['audio', 'core', 'research'],
      accepted_disclosure: ['hash-speech', 'hash-model', 'hash-review', 'hash-study', 'hash-both'],
      ai_notice_version: 'ai-notice-draft-0123456789ab',
      evidence_ref: 'form-1',
      research_assent: true,
    });
  });
  it('says the minors assent was given only when research is chosen and the assent ticked', () => {
    expect(toBody({ ...ticked(initialForm(['audio'])), assent: true }, OFFER, 'grant', 'guardian')?.research_assent).toBe(false);
    expect(toBody({ ...ticked(initialForm(['research'])), assent: true }, OFFER, 'grant', 'guardian')?.research_assent).toBe(true);
  });
  it('sends no reference with an update, whatever was typed', () => {
    const body = toBody({ ...ticked(initialForm(['audio'])), evidenceRef: 'typed anyway' }, OFFER, 'update', 'guardian');
    expect(body?.evidence_ref).toBe('');
    expect(body?.scopes).toEqual(['audio', 'core']);
  });
  it('sends a scope that the offer does not list never: the body only has what was offered', () => {
    const body = toBody({ ...ticked(initialForm()), scopes: ['core', 'everything'] }, OFFER, 'grant', 'guardian');
    expect(body?.scopes).toEqual(['core']);
  });
  it('is the same body for the same choice, however it was reached', () => {
    fc.assert(
      fc.property(fc.subarray(['audio', 'research']), fc.subarray(['audio', 'research']), (first, second) => {
        const chosen = [...new Set([...first, ...second])];
        const a = chosen.reduce((form, scope) => setScope(form, scope, true), initialForm());
        const b = [...chosen].reverse().reduce((form, scope) => setScope(form, scope, true), initialForm());
        const finish = (form: ConsentForm): ConsentForm => ({ ...ticked(form), assent: true });
        expect(toBody(finish(a), OFFER, 'grant', 'guardian')).toEqual(toBody(finish(b), OFFER, 'grant', 'guardian'));
      }),
    );
  });
  it('always covers what the scopes it asks for need: every company shown for a chosen scope is accepted', () => {
    fc.assert(
      fc.property(fc.subarray(['audio', 'research']), (extra) => {
        const form = { ...ticked(extra.reduce((now, scope) => setScope(now, scope, true), initialForm())), assent: true };
        const body = toBody(form, OFFER, 'grant', 'guardian');
        const needed = OFFER.processors.filter((p) => p.scopes.some((scope) => body?.scopes.includes(scope))).map((p) => p.entry_hash);
        expect(body?.accepted_disclosure).toEqual(needed);
        expect(body?.scopes.includes(RESEARCH)).toBe(extra.includes('research'));
      }),
    );
  });
});

describe('an adults own consent', () => {
  it('asks nothing typed and no assent: the session is the evidence and the consent is the assent', () => {
    expect(missing(initialForm(['research']), 'grant', 'adult')).toEqual(['notice', 'disclosure']);
    expect(missing({ ...initialForm(['research']), noticeRead: true, disclosureRead: true }, 'grant', 'adult')).toEqual([]);
  });
  it('sends no reference and no assent flag', () => {
    const form = { ...initialForm(['research']), noticeRead: true, disclosureRead: true, evidenceRef: 'ignored', assent: true };
    const body = toBody(form, OFFER, 'grant', 'adult');
    expect(body?.evidence_ref).toBe('');
    expect(body?.research_assent).toBe(false);
    expect(body?.scopes).toEqual(['core', 'research']);
  });
  it('is the adult for their own account and the guardian for a learner of theirs', () => {
    expect(holderOf({ kind: 'self' })).toBe('adult');
    expect(holderOf({ kind: 'learner', id: 'c1' })).toBe('guardian');
  });
});
