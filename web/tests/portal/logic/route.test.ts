import fc from 'fast-check';
import { describe, expect, it } from 'vitest';
import { HOME, SECTIONS, childOf, formatRoute, isId, parseRoute, type Route } from '../../../src/portal/logic/route';

const id = fc.stringMatching(/^[A-Za-z0-9_.:-]{1,100}$/).filter((value) => value !== 'new');
const route: fc.Arbitrary<Route> = fc.oneof(
  fc.constant<Route>({ name: 'home' }),
  fc.constant<Route>({ name: 'notice' }),
  fc.constant<Route>({ name: 'newChild' }),
  id.map<Route>((value) => ({ name: 'child', id: value })),
  fc.tuple(id, fc.constantFrom(...SECTIONS)).map<Route>(([value, section]) => ({ name: 'section', id: value, section })),
);

describe('the address and the screen', () => {
  it('names each screen by one address', () => {
    expect(formatRoute({ name: 'home' })).toBe('#/');
    expect(formatRoute({ name: 'notice' })).toBe('#/notice');
    expect(formatRoute({ name: 'newChild' })).toBe('#/children/new');
    expect(formatRoute({ name: 'child', id: 'id-3' })).toBe('#/children/id-3');
    for (const section of SECTIONS) expect(formatRoute({ name: 'section', id: 'id-3', section })).toBe(`#/children/id-3/${section}`);
  });
  it('reads those addresses back, with or without the hash and a trailing slash', () => {
    expect(parseRoute('#/children/id-3/consent')).toEqual({ name: 'section', id: 'id-3', section: 'consent' });
    expect(parseRoute('/children/id-3/consent/')).toEqual({ name: 'section', id: 'id-3', section: 'consent' });
    expect(parseRoute('#/children/id-3')).toEqual({ name: 'child', id: 'id-3' });
    expect(parseRoute('#/children/new')).toEqual({ name: 'newChild' });
    expect(parseRoute('#/notice')).toEqual({ name: 'notice' });
  });
  it('is home for no address, the root and an address that is not one of ours', () => {
    for (const hash of ['', '#', '#/', '/', '#/nowhere', '#/children', '#/children/', '#/notice/more', '#/children/new/consent', '#/children/id-3/unknown', '#/children/id-3/consent/extra', '#content', '#/Children/id-3', '#/children/a b', '#/children/é', `#/children/${'x'.repeat(101)}`, '#/children/id-3/CONSENT']) {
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
        if (found.name === 'child' || found.name === 'section') expect(isId(found.id)).toBe(true);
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
  it('says which child a screen is about', () => {
    expect(childOf({ name: 'home' })).toBeNull();
    expect(childOf({ name: 'notice' })).toBeNull();
    expect(childOf({ name: 'newChild' })).toBeNull();
    expect(childOf({ name: 'child', id: 'a' })).toBe('a');
    expect(childOf({ name: 'section', id: 'b', section: 'limit' })).toBe('b');
  });
  it('has the five sections that the server has screens for', () => {
    expect([...SECTIONS]).toEqual(['consent', 'limit', 'safety', 'progress', 'deletion']);
  });
});
