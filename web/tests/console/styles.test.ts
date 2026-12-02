import { readFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import { describe, expect, it } from 'vitest';

const css = readFileSync(fileURLToPath(new URL('../../src/console/console.css', import.meta.url)), 'utf8');

function rule(selector: string): string {
  const escaped = selector.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
  const match = new RegExp(`(?:^|\\})\\s*${escaped}\\s*\\{([^}]*)\\}`, 'm').exec(css);
  expect(match, selector).not.toBeNull();
  return match?.[1] ?? '';
}
const token = (name: string): string => {
  const match = new RegExp(`--${name}:\\s*(#[0-9a-fA-F]{6})`).exec(css);
  expect(match, name).not.toBeNull();
  return match?.[1] ?? '';
};
const channel = (v: number): number => {
  const c = v / 255;
  return c <= 0.03928 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4;
};
const luminance = (hex: string): number => {
  const n = Number.parseInt(hex.slice(1), 16);
  return 0.2126 * channel((n >> 16) & 255) + 0.7152 * channel((n >> 8) & 255) + 0.0722 * channel(n & 255);
};
const contrast = (a: string, b: string): number => {
  const [hi, lo] = [luminance(a), luminance(b)].sort((x, y) => y - x) as [number, number];
  return (hi + 0.05) / (lo + 0.05);
};

describe('the stylesheet, for a teacher at a laptop or a tablet', () => {
  it('asks for touch targets of at least 44 px and applies them to every kind of control', () => {
    expect(Number(/--touch:\s*(\d+)px/.exec(css)?.[1])).toBeGreaterThanOrEqual(44);
    for (const selector of ['.btn', '.option', '.langs button']) expect(rule(selector), selector).toMatch(/min-height:\s*var\(--touch\)/);
    expect(rule('.answered summary')).toMatch(/min-height:\s*var\(--touch\)/);
    expect(rule('.langs button')).toMatch(/min-width:\s*var\(--touch\)/);
    expect(rule('.row-actions .btn')).toMatch(/min-height:\s*var\(--touch\)/);
  });
  it('makes the two commands that cannot wait larger than the rest', () => {
    expect(rule('.strip-actions .btn')).toMatch(/min-height:\s*3rem/);
  });
  it('keeps the strip and the alerts in view while the rest scrolls, within a bound', () => {
    expect(rule('.top-block')).toMatch(/position:\s*sticky/);
    expect(rule('.top-block')).toMatch(/max-height:\s*60vh/);
  });
  it('is one column and widens to two only for a wide screen', () => {
    expect(css).toMatch(/@media \(min-width: 64rem\)/);
    expect(css).not.toMatch(/@media\s*\([^)]*max-width/);
    expect(rule('.page')).toMatch(/width:\s*100%/);
  });
  it('breaks Korean between words and never lets a long token widen the page', () => {
    expect(rule('body')).toMatch(/word-break:\s*keep-all/);
    expect(rule('body')).toMatch(/overflow-wrap:\s*anywhere/);
  });
  it('shows where the focus is, and takes it away only from what the page itself focuses', () => {
    expect(rule(':focus-visible')).toMatch(/outline:\s*3px solid var\(--focus\)/);
    const without = [...css.matchAll(/([^{}]+)\{[^}]*outline:\s*none[^}]*\}/g)].map((m) => (m[1] ?? '').trim());
    expect(without).toEqual(['main:focus,\nh1:focus']);
  });
  it('has a live region that is hidden from the eye and not from a screen reader', () => {
    const r = rule('.sr-only');
    expect(r).toMatch(/position:\s*absolute/);
    expect(r).not.toMatch(/display:\s*none|visibility:\s*hidden/);
  });
  it('has no motion at all, and no flashing', () => {
    expect(css).not.toMatch(/\banimation(?:-[a-z-]+)?\s*:|\btransition(?:-[a-z-]+)?\s*:|@keyframes|blink/);
  });
  it('lets the text be selected, is light, and references no file, font or address', () => {
    expect(css).not.toMatch(/user-select\s*:\s*none/);
    expect(css).toMatch(/color-scheme:\s*light/);
    expect(css).not.toMatch(/@import|url\s*\(|@font-face|https?:/i);
  });
  it('draws a critical alert apart from a notice by more than colour: a thicker border and larger words', () => {
    expect(rule('.alert.critical')).toMatch(/border-width:\s*3px/);
    expect(rule('.alert.critical .alert-title')).toMatch(/font-size:\s*1\.3rem/);
  });
});

describe('the colours', () => {
  const pairs: [string, string, string][] = [
    ['ink', 'bg', 'text on the page'], ['ink', 'card', 'text on a card'], ['muted', 'card', 'quiet text'], ['muted', 'bg', 'quiet text on the page'],
    ['primary-ink', 'primary', 'the main button'], ['danger-ink', 'danger', 'the button that ends'], ['danger', 'card', 'the outlined end button'],
    ['primary', 'card', 'a link'], ['ok', 'ok-bg', 'what worked'], ['bad', 'bad-bg', 'a critical alert and a refusal'], ['warn-ink', 'warn-bg', 'a notice and the draft mark'],
  ];
  for (const [front, back, what] of pairs) {
    it(`gives ${what} a contrast of at least 4.5:1`, () => {
      expect(contrast(token(front), token(back)), `${front} on ${back}`).toBeGreaterThanOrEqual(4.5);
    });
  }
  it('gives the border of a button at least 3:1 against the card', () => {
    expect(contrast('#7b8499', token('card'))).toBeGreaterThanOrEqual(3);
    expect(rule('.btn')).toContain('#7b8499');
  });
  it('measures contrast correctly', () => {
    expect(contrast('#000000', '#ffffff')).toBeCloseTo(21, 5);
  });
});
