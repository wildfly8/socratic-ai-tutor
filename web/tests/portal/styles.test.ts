import { readFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import { describe, expect, it } from 'vitest';

const css = readFileSync(fileURLToPath(new URL('../../src/portal/portal.css', import.meta.url)), 'utf8');

/** The declarations of the first rule whose selector is exactly `selector`. */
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
const channel = (value: number): number => {
  const c = value / 255;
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

describe('the stylesheet, for a guardian on a phone', () => {
  it('asks for touch targets of at least 44 px and applies them to buttons, links that look like them, choices and fields', () => {
    expect(Number(/--touch:\s*(\d+)px/.exec(css)?.[1])).toBeGreaterThanOrEqual(44);
    for (const selector of ['.btn', '.option', '.link', '.brand', 'summary']) expect(rule(selector), selector).toMatch(/min-height:\s*var\(--touch\)/);
    expect(rule("input[type='text'],\nselect")).toMatch(/min-height:\s*var\(--touch\)/);
    expect(rule('.langs button')).toMatch(/min-height:\s*var\(--touch\)/);
    expect(rule('.langs button')).toMatch(/min-width:\s*var\(--touch\)/);
  });
  it('sets fields in 16 px or more, so that a phone does not zoom in when one is touched', () => {
    expect(rule("input[type='text'],\nselect")).toMatch(/font-size:\s*1rem/);
    expect(css).toMatch(/font-size:\s*100%/);
  });
  it('is one column on a phone and widens only for a wider screen', () => {
    expect(css).not.toMatch(/@media\s*\([^)]*max-width/);
    expect(css).toMatch(/@media \(min-width: 40rem\)/);
    expect(rule('.page')).toMatch(/max-width:\s*42rem/);
    expect(rule('.page')).toMatch(/width:\s*100%/);
  });
  it('makes room for the notch and the home bar', () => {
    expect(css).toMatch(/env\(safe-area-inset-top\)/);
    expect(css).toMatch(/env\(safe-area-inset-bottom\)/);
  });
  it('breaks Korean between words and never lets a long token widen the page', () => {
    expect(rule('body')).toMatch(/word-break:\s*keep-all/);
    expect(rule('body')).toMatch(/overflow-wrap:\s*anywhere/);
  });
  it('uses a font stack of the phone’s own, with Korean first-class', () => {
    expect(css).toMatch(/font-family:[^;]*Apple SD Gothic Neo[^;]*Noto Sans KR/);
  });
  it('shows where the focus is, on every control, and takes it away only from what is focused by the page itself', () => {
    expect(rule(':focus-visible')).toMatch(/outline:\s*3px solid var\(--focus\)/);
    const withoutOutline = [...css.matchAll(/([^{}]+)\{[^}]*outline:\s*none[^}]*\}/g)].map((match) => (match[1] ?? '').trim());
    expect(withoutOutline).toEqual(['main:focus,\nh1:focus']);
  });
  it('hides the skip link above the page until the keyboard reaches it', () => {
    expect(rule('.skip')).toMatch(/inset-block-start:\s*-4rem/);
    expect(rule('.skip:focus')).toMatch(/inset-block-start:\s*0\.5rem/);
  });
  it('lets the text be selected and copied, and has no motion at all', () => {
    expect(css).not.toMatch(/user-select\s*:\s*none|-webkit-touch-callout/);
    expect(css).not.toMatch(/\banimation(?:-[a-z-]+)?\s*:|\btransition(?:-[a-z-]+)?\s*:|@keyframes/);
  });
  it('is light, and says so', () => {
    expect(css).toMatch(/color-scheme:\s*light/);
  });
  it('references no file, font or address', () => {
    expect(css).not.toMatch(/@import|url\s*\(|@font-face|https?:/i);
  });
});

describe('the colours', () => {
  const pairs: [string, string, string, number][] = [
    ['ink', 'bg', 'text on the page', 4.5],
    ['ink', 'card', 'text on a card', 4.5],
    ['muted', 'card', 'quiet text on a card', 4.5],
    ['muted', 'bg', 'quiet text on the page', 4.5],
    ['primary-ink', 'primary', 'the main button', 4.5],
    ['danger-ink', 'danger', 'the button that deletes', 4.5],
    ['danger', 'card', 'the outlined delete button', 4.5],
    ['primary', 'card', 'a link', 4.5],
    ['ok', 'ok-bg', 'a result that worked', 4.5],
    ['bad', 'bad-bg', 'a result that was refused', 4.5],
    ['warn-ink', 'warn-bg', 'a notice that needs attention and the draft mark', 4.5],
  ];
  for (const [front, back, what, minimum] of pairs) {
    it(`gives ${what} a contrast of at least ${minimum}:1`, () => {
      expect(contrast(token(front), token(back)), `${front} on ${back}`).toBeGreaterThanOrEqual(minimum);
    });
  }
  it('gives the border of a field at least 3:1 against the page, since the border is what shows where to type', () => {
    expect(contrast('#7b8499', token('card'))).toBeGreaterThanOrEqual(3);
  });
  it('measures contrast correctly: black on white is 21:1, a colour on itself is 1:1', () => {
    expect(contrast('#000000', '#ffffff')).toBeCloseTo(21, 5);
    expect(contrast('#336699', '#336699')).toBeCloseTo(1, 5);
  });
});
