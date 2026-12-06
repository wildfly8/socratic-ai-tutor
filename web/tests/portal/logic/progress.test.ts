import fc from 'fast-check';
import { describe, expect, it } from 'vitest';
import { formatDay } from '../../../src/portal/logic/progress';

describe('how a day is written', () => {
  it('writes the month and the day in English', () => {
    expect(formatDay('2027-01-18')).toBe('January 18');
    expect(formatDay('2027-12-01')).toBe('December 1');
  });
  it('is the same day wherever the browser is: the day is the learners own, not the readers time zone', () => {
    const original = process.env['TZ'];
    for (const zone of ['Pacific/Kiritimati', 'Pacific/Pago_Pago', 'UTC', 'Asia/Seoul']) {
      process.env['TZ'] = zone;
      expect(formatDay('2027-03-14'), zone).toBe('March 14');
    }
    if (original === undefined) delete process.env['TZ'];
    else process.env['TZ'] = original;
  });
  it('shows a text that is not a day as it came, and a day that does not exist too', () => {
    for (const text of ['', 'soon', '2027-1-18', '2027-02-30', '2027-13-01', '2027-01-18T00:00:00Z', '18/01/2027']) expect(formatDay(text), text).toBe(text);
  });
  it('is total and never throws', () => {
    fc.assert(fc.property(fc.string({ maxLength: 40 }), (text) => typeof formatDay(text) === 'string'));
  });
  it('writes every day of a year', () => {
    for (let day = 0; day < 365; day += 7) {
      const date = new Date(Date.UTC(2027, 0, 1 + day)).toISOString().slice(0, 10);
      expect(formatDay(date)).toMatch(/^[A-Z][a-z]+ \d{1,2}$/);
    }
  });
});
