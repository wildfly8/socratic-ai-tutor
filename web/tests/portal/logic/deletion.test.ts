import fc from 'fast-check';
import { describe, expect, it } from 'vitest';
import { typedMatches } from '../../../src/portal/logic/deletion';

describe('the typed confirmation of a deletion', () => {
  it('is the nickname, in any case and with any margins', () => {
    for (const typed of ['Bori', 'bori', 'BORI', '  Bori  ', '\tBori\n']) expect(typedMatches(typed, 'Bori'), typed).toBe(true);
  });
  it('is not another name, a part of it, more than it or nothing', () => {
    for (const typed of ['Bor', 'Boriii', 'Bo ri', '', '   ', 'delete', 'Bori Bori', 'ori']) expect(typedMatches(typed, 'Bori'), typed).toBe(false);
    expect(typedMatches('', '')).toBe(false); // an empty name is never confirmed by typing nothing
  });
  it('sees the same letters whichever way the keyboard made them', () => {
    const decomposed = '보리'.normalize('NFD');
    expect(decomposed).not.toBe('보리');
    expect(typedMatches(decomposed, '보리')).toBe(true);
    expect(typedMatches('보리', decomposed)).toBe(true);
    expect(typedMatches('Zoë', 'Zoë')).toBe(true);
  });
  it('does not take an invisible character for nothing', () => {
    expect(typedMatches('​Bori', 'Bori')).toBe(false);
  });
  it('confirms any nickname typed back exactly, and nothing of another length', () => {
    fc.assert(
      fc.property(fc.string({ minLength: 1, maxLength: 40 }).filter((value) => value.trim() !== ''), (name) => {
        expect(typedMatches(name, name)).toBe(true);
        expect(typedMatches(`${name}x`, name)).toBe(false);
      }),
    );
  });
});
