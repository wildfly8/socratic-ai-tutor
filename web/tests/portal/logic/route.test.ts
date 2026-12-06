import fc from 'fast-check';
import { describe, expect, it } from 'vitest';
import { HOME, SECTIONS, formatRoute, isId, pageOf, parseRoute, type Route } from '../../../src/portal/logic/route';

const id = fc.stringMatching(/^[A-Za-z0-9_.:-]{1,100}$/).filter((value) => value !== 'new');
const route: fc.Arbitrary<Route> = fc.oneof(
  fc.constant<Route>({ name: 'home' }),
  fc.constant<Route>({ name: 'notice' }),
  fc.constant<Route>({ name: 'me' }),
  fc.constantFrom(...SECTIONS).map<Route>((section) => ({ name: 'section', subject: { kind: 'self' }, section })),
  fc.constant<Route>({ name: 'newLearner' }),
  id.map<Route>((value) => ({ name: 'learner', id: value })),
  fc.tuple(id, fc.constantFrom(...SECTIONS)).map<Route>(([value, section]) => ({ name: 'section', subject: { kind: 'learner', id: value }, section })),
);

describe('the address and the screen', () => {
  it('names each screen by one address', () => {
    expect(formatRoute({ name: 'home' })).toBe('#/');
    expect(formatRoute({ name: 'notice' })).toBe('#/notice');
    expect(formatRoute({ name: 'newLearner' })).toBe('#/learners/new');
    expect(formatRoute({ name: 'learner', id: 'id-3' })).toBe('#/learners/id-3');
    for (const section of SECTIONS) expect(formatRoute({ name: 'section', subject: { kind: 'learner', id: 'id-3' }, section })).toBe(`#/learners/id-3/${section}`);
  });
  it('reads those addresses back, with or without the hash and a trailing slash', () => {
    expect(parseRoute('#/learners/id-3/consent')).toEqual({ name: 'section', subject: { kind: 'learner', id: 'id-3' }, section: 'consent' });
    expect(parseRoute('/learners/id-3/consent/')).toEqual({ name: 'section', subject: { kind: 'learner', id: 'id-3' }, section: 'consent' });
    expect(parseRoute('#/learners/id-3')).toEqual({ name: 'learner', id: 'id-3' });
    expect(parseRoute('#/learners/new')).toEqual({ name: 'newLearner' });
    expect(parseRoute('#/notice')).toEqual({ name: 'notice' });
  });
  it('is home for no address, the root and an address that is not one of ours', () => {
    for (const hash of ['', '#', '#/', '/', '#/nowhere', '#/learners', '#/learners/', '#/notice/more', '#/learners/new/consent', '#/learners/id-3/unknown', '#/learners/id-3/consent/extra', '#content', '#/Children/id-3', '#/learners/a b', '#/learners/é', `#/learners/${'x'.repeat(101)}`, '#/learners/id-3/CONSENT']) {
      expect(parseRoute(hash), hash).toEqual(HOME);
    }
  });
  it('reads an address back as the screen it was made from', () => {
    fc.assert(
      fc.property(route, (screen) => {
        expect(parseRoute(formatRoute(screen))).toEqual(screen);
      }),
    );
  });
  it('is total: any text is some screen, and one whose id is valid', () => {
    fc.assert(
      fc.property(fc.string({ maxLength: 200 }), (text) => {
        const found = parseRoute(text);
        if (found.name === 'learner') expect(isId(found.id)).toBe(true);
        if (found.name === 'section' && found.subject.kind === 'learner') expect(isId(found.subject.id)).toBe(true);
        expect(parseRoute(formatRoute(found))).toEqual(found);
      }),
    );
  });
  it('accepts as an id what the server accepts, and nothing else', () => {
    expect(isId('id-3')).toBe(true);
    expect(isId('0197c9e4-2b7e-7f23-a5d2-1c3f4b5a6978')).toBe(true);
    expect(isId('a.b:c_d-e')).toBe(true);
    expect(isId('x'.repeat(100))).toBe(true);
    for (const bad of ['', 'x'.repeat(101), 'a b', 'a/b', 'é', 'a\n', 'a;b', '..%2f', '<script>']) expect(isId(bad), bad).toBe(false);
  });
  it('names the signed-in learners own screens under me', () => {
    expect(formatRoute({ name: 'me' })).toBe('#/me');
    expect(formatRoute({ name: 'section', subject: { kind: 'self' }, section: 'progress' })).toBe('#/me/progress');
    expect(parseRoute('#/me')).toEqual({ name: 'me' });
    expect(parseRoute('#/me/limit')).toEqual({ name: 'section', subject: { kind: 'self' }, section: 'limit' });
    expect(parseRoute('#/me/unknown')).toEqual(HOME);
    expect(parseRoute('#/me/limit/extra')).toEqual(HOME);
  });
  it('says the page that a subjects sections hang from', () => {
    expect(pageOf({ kind: 'self' })).toEqual({ name: 'me' });
    expect(pageOf({ kind: 'learner', id: 'b' })).toEqual({ name: 'learner', id: 'b' });
  });
  it('has the five sections that the server has screens for', () => {
    expect([...SECTIONS]).toEqual(['consent', 'limit', 'safety', 'progress', 'deletion']);
  });
});
