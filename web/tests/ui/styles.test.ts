import { readFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import { describe, expect, it } from 'vitest';

const css = readFileSync(fileURLToPath(new URL('../../src/styles.css', import.meta.url)), 'utf8');

/** The text of the first block that opens with `header`, braces matched. */
function blockOf(text: string, header: string): { start: number; end: number } {
  const start = text.indexOf(header);
  expect(start).toBeGreaterThanOrEqual(0);
  let depth = 0;
  for (let i = text.indexOf('{', start); i < text.length; i++) {
    if (text[i] === '{') depth += 1;
    if (text[i] === '}') {
      depth -= 1;
      if (depth === 0) return { start, end: i };
    }
  }
  throw new Error('the block does not close');
}

describe('the stylesheet', () => {
  it('keeps every animation and transition inside prefers-reduced-motion: no-preference, so that none runs for a child who has asked for less', () => {
    const motion = blockOf(css, '@media (prefers-reduced-motion: no-preference)');
    const outside = css.slice(0, motion.start) + css.slice(motion.end);
    expect(outside).not.toMatch(/\banimation(?:-[a-z-]+)?\s*:|\btransition(?:-[a-z-]+)?\s*:|@keyframes/);
    expect(css.slice(motion.start, motion.end)).toMatch(/animation:/); // and there is motion to turn off
    expect(css.slice(motion.start, motion.end)).toMatch(/@keyframes/);
  });
  it('asks for touch targets of at least 96 px and applies them to every button', () => {
    expect(Number(/--touch:\s*(\d+)px/.exec(css)?.[1])).toBeGreaterThanOrEqual(96);
    const rule = /\.start,\s*\.talk,\s*\.retry\s*\{([^}]*)\}/.exec(css)?.[1] ?? '';
    expect(rule).toMatch(/min-width:\s*var\(--touch\)/);
    expect(rule).toMatch(/min-height:\s*var\(--touch\)/);
    expect(rule).toMatch(/border-radius:\s*50%/);
  });
  it('fits the screen to the tablet: it never scrolls, and the stage takes what the character\u2019s controls leave', () => {
    const screen = /\.screen\s*\{([^}]*)\}/.exec(css)?.[1] ?? '';
    expect(screen).toMatch(/height:\s*100dvh/);
    expect(screen).toMatch(/overflow:\s*hidden/);
    expect(screen).toMatch(/grid-template-rows:\s*auto minmax\(0, 1fr\) auto auto/);
    expect(css).toMatch(/@media \(orientation: portrait\)/);
    for (const button of ['start', 'talk', 'retry']) expect(css).toMatch(new RegExp(`\\.${button}\\s*\\{[^}]*dvh`)); // sized by the screen's height, so that they fit under the character
  });
  it('turns off the long-press callout, the text selection and the double-tap zoom that a child\u2019s fingers would trigger', () => {
    expect(css).toMatch(/user-select:\s*none/);
    expect(css).toMatch(/-webkit-touch-callout:\s*none/);
    expect(css).toMatch(/touch-action:\s*manipulation/);
    expect(css).toMatch(/touch-action:\s*none/);
  });
  it('poses every state without motion: each phase that changes the character has a rule of its own', () => {
    for (const phase of ['idle', 'listening', 'thinking', 'speaking', 'connecting', 'offline', 'blocked', 'fenced', 'ended']) {
      expect(css).toContain(`[data-phase='${phase}']`);
    }
  });
  it('references no file, font or address', () => {
    expect(css).not.toMatch(/@import|url\s*\(|@font-face|https?:/i);
  });
  it('uses a font stack of the tablet\u2019s own, with Korean first-class', () => {
    expect(css).toMatch(/font-family:[^;]*Apple SD Gothic Neo[^;]*Noto Sans KR/);
  });
});
