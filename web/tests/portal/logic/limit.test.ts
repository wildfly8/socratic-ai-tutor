import fc from 'fast-check';
import { describe, expect, it } from 'vitest';
import { limitChoices, nearestChoice } from '../../../src/portal/logic/limit';

describe('the choices for the daily time', () => {
  it('runs from the lowest to the highest by the step, both ends in', () => {
    expect(limitChoices({ min: 10, max: 60, step: 5 })).toEqual([10, 15, 20, 25, 30, 35, 40, 45, 50, 55, 60]);
    expect(limitChoices({ min: 10, max: 60, step: 25 })).toEqual([10, 35, 60]);
    expect(limitChoices({ min: 10, max: 10, step: 5 })).toEqual([10]);
  });
  it('stops at the last step that is not past the highest', () => {
    expect(limitChoices({ min: 10, max: 58, step: 5 })).toEqual([10, 15, 20, 25, 30, 35, 40, 45, 50, 55]);
  });
  it('is empty for a range that is none', () => {
    expect(limitChoices({ min: 10, max: 60, step: 0 })).toEqual([]);
    expect(limitChoices({ min: 10, max: 60, step: -5 })).toEqual([]);
    expect(limitChoices({ min: 60, max: 10, step: 5 })).toEqual([]);
    expect(limitChoices({ min: 10, max: 60, step: Number.NaN })).toEqual([]);
  });
  it('is increasing, inside the range and never repeats', () => {
    fc.assert(
      fc.property(fc.integer({ min: 1, max: 100 }), fc.integer({ min: 0, max: 200 }), fc.integer({ min: 1, max: 30 }), (min, extra, step) => {
        const choices = limitChoices({ min, max: min + extra, step });
        expect(choices[0]).toBe(min);
        expect(choices.every((value, index) => index === 0 || value - (choices[index - 1] ?? 0) === step)).toBe(true);
        expect(choices.every((value) => value >= min && value <= min + extra)).toBe(true);
      }),
    );
  });
});

describe('the choice nearest to what is set', () => {
  const choices = [10, 15, 20, 25, 30];
  it('is the setting when it is a choice', () => {
    for (const value of choices) expect(nearestChoice(value, choices)).toBe(value);
  });
  it('is the nearest when it is not, the lower of two that are as near', () => {
    expect(nearestChoice(11, choices)).toBe(10);
    expect(nearestChoice(14, choices)).toBe(15);
    expect(nearestChoice(12, choices)).toBe(10);
    expect(nearestChoice(0, choices)).toBe(10);
    expect(nearestChoice(100, choices)).toBe(30);
  });
  it('is the lower of two that are exactly as near', () => {
    expect(nearestChoice(12.5, choices)).toBe(10);
    expect(nearestChoice(17.5, choices)).toBe(15);
    expect(nearestChoice(27.5, choices)).toBe(25);
  });
  it('is nothing when there is no choice', () => {
    expect(nearestChoice(20, [])).toBeNull();
  });
});
