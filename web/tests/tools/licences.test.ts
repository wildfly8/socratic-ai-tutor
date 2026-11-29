import fc from 'fast-check';
import { describe, expect, it } from 'vitest';
import { ALLOWED, expressionAllowed, licenceExpression } from '../../tools/check-licences.mjs';

describe('the licences that Dependency Rule 4 allows for the talk screen', () => {
  it('are the permissive ones the constitution lists, and no more', () => {
    expect([...ALLOWED].sort()).toEqual(['0BSD', 'Apache-2.0', 'BSD-2-Clause', 'BSD-3-Clause', 'BlueOak-1.0.0', 'CC0-1.0', 'ISC', 'MIT', 'MPL-2.0', 'Python-2.0']);
  });
});

describe('expressionAllowed', () => {
  it('passes each licence on the list by itself, whatever the case it is written in', () => {
    for (const id of ALLOWED) {
      expect(expressionAllowed(id)).toBe(true);
      expect(expressionAllowed(id.toLowerCase())).toBe(true);
    }
  });
  it('refuses a copyleft licence, a restrictive one, an unlisted one and an invented one', () => {
    for (const id of ['GPL-3.0', 'GPL-2.0-only', 'AGPL-3.0', 'LGPL-3.0', 'CC-BY-4.0', 'CC-BY-SA-4.0', 'SSPL-1.0', 'UNLICENSED', 'BSD', 'Apache2', 'WTFPL', 'Zlib', 'Unlicense']) {
      expect(expressionAllowed(id), id).toBe(false);
    }
  });
  it('passes an OR when either side passes and an AND only when both do', () => {
    expect(expressionAllowed('(MIT OR GPL-3.0)')).toBe(true);
    expect(expressionAllowed('GPL-3.0 OR MIT')).toBe(true);
    expect(expressionAllowed('GPL-3.0 OR AGPL-3.0')).toBe(false);
    expect(expressionAllowed('MIT AND Apache-2.0')).toBe(true);
    expect(expressionAllowed('MIT AND GPL-3.0')).toBe(false);
    expect(expressionAllowed('(MIT AND Zlib)')).toBe(false);
  });
  it('binds AND tighter than OR and keeps what parentheses say', () => {
    expect(expressionAllowed('MIT OR GPL-3.0 AND AGPL-3.0')).toBe(true); // MIT OR (GPL AND AGPL)
    expect(expressionAllowed('(MIT OR GPL-3.0) AND AGPL-3.0')).toBe(false);
    expect(expressionAllowed('GPL-3.0 AND AGPL-3.0 OR MIT')).toBe(true);
    expect(expressionAllowed('((MIT))')).toBe(true);
  });
  it('reads WITH as the licence it qualifies, and "or later" as the licence', () => {
    expect(expressionAllowed('Apache-2.0 WITH LLVM-exception')).toBe(true);
    expect(expressionAllowed('GPL-2.0 WITH Classpath-exception-2.0')).toBe(false);
    expect(expressionAllowed('Apache-2.0+')).toBe(true);
    expect(expressionAllowed('GPL-3.0+')).toBe(false);
  });
  it('refuses to guess at an expression that is not well formed', () => {
    for (const text of ['', '   ', '(', ')', 'MIT OR', 'AND MIT', 'MIT AND OR ISC', '(MIT', 'MIT)', 'MIT ISC', 'MIT WITH', 'WITH', 'MIT OR (']) {
      expect(() => expressionAllowed(text), JSON.stringify(text)).toThrow();
    }
    expect(() => expressionAllowed(5 as unknown as string)).toThrow();
  });
  it('agrees with a plain evaluation of OR-lists and AND-lists of ids', () => {
    const id = fc.constantFrom('MIT', 'ISC', 'GPL-3.0', 'AGPL-3.0', 'Apache-2.0', 'Zlib');
    const ok = (name: string): boolean => (ALLOWED as readonly string[]).includes(name);
    fc.assert(
      fc.property(fc.array(id, { minLength: 1, maxLength: 5 }), (ids) => {
        expect(expressionAllowed(ids.join(' OR '))).toBe(ids.some(ok));
        expect(expressionAllowed(ids.join(' AND '))).toBe(ids.every(ok));
      }),
    );
  });
});

describe('licenceExpression', () => {
  it('reads the three ways that a package says it', () => {
    expect(licenceExpression({ license: 'MIT' })).toBe('MIT');
    expect(licenceExpression({ license: { type: 'ISC', url: 'x' } })).toBe('ISC');
    expect(licenceExpression({ licenses: [{ type: 'MIT' }, { type: 'Apache-2.0' }] })).toBe('(MIT) OR (Apache-2.0)');
  });
  it('says none for a package that does not say', () => {
    expect(licenceExpression({})).toBeNull();
    expect(licenceExpression({ license: 5 })).toBeNull();
    expect(licenceExpression({ licenses: [] })).toBeNull();
    expect(licenceExpression({ licenses: [{ type: 'MIT' }, {}] })).toBeNull();
  });
});
