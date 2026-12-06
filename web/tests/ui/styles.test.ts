import { readFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import { describe, expect, it } from 'vitest';

const css = readFileSync(fileURLToPath(new URL('../../src/styles.css', import.meta.url)), 'utf8');

/** The text of the first block that opens with `header`, braces matched; `body` is what lies between the outer braces. */
function blockOf(text: string, header: string): { start: number; end: number; body: string } {
  const start = text.indexOf(header);
  expect(start, `the stylesheet has no "${header}"`).toBeGreaterThanOrEqual(0);
  let depth = 0;
  const open = text.indexOf('{', start);
  for (let i = open; i < text.length; i++) {
    if (text[i] === '{') depth += 1;
    if (text[i] === '}') {
      depth -= 1;
      if (depth === 0) return { start, end: i, body: text.slice(open + 1, i) };
    }
  }
  throw new Error('the block does not close');
}

/** The declarations of the first rule whose selector list is exactly `selector`. */
function rule(selector: string): string {
  const escaped = selector.replace(/[.*+?^${}()|[\]\\]/g, '\\$&').replace(/,\s*/g, ',\\s*');
  const found = new RegExp(`(?:^|\\n)${escaped}\\s*\\{([^}]*)\\}`).exec(css);
  expect(found, `the stylesheet has no rule for "${selector}"`).not.toBeNull();
  return found?.[1] ?? '';
}

// --- WCAG 2.x contrast, computed here from the definition and not taken from the sources ------------------------------------

function channel(value: number): number {
  const s = value / 255;
  return s <= 0.03928 ? s / 12.92 : ((s + 0.055) / 1.055) ** 2.4;
}

function luminance(hex: string): number {
  const n = Number.parseInt(hex.slice(1), 16);
  return 0.2126 * channel((n >> 16) & 255) + 0.7152 * channel((n >> 8) & 255) + 0.0722 * channel(n & 255);
}

function contrast(a: string, b: string): number {
  const [hi, lo] = [luminance(a), luminance(b)].sort((x, y) => y - x) as [number, number];
  return (hi + 0.05) / (lo + 0.05);
}

describe('the contrast measure', () => {
  it('agrees with the values the standard and its worked examples give', () => {
    expect(contrast('#000000', '#ffffff')).toBeCloseTo(21, 5);
    expect(contrast('#ffffff', '#ffffff')).toBeCloseTo(1, 5);
    expect(contrast('#767676', '#ffffff')).toBeGreaterThanOrEqual(4.5); // the lightest grey that passes AA on white
    expect(contrast('#777777', '#ffffff')).toBeLessThan(4.5);
    expect(contrast('#ffffff', '#767676')).toBe(contrast('#767676', '#ffffff')); // symmetric
    expect(contrast('#0000ff', '#ffffff')).toBeCloseTo(8.59, 2);
  });
});

// --- the tokens, in the light scheme and in the dark one ---------------------------------------------------------------------

type Tokens = Record<string, string>;

function colorTokens(body: string): Tokens {
  const tokens: Tokens = {};
  for (const [, name, value] of body.matchAll(/--([a-z-]+):\s*(#[0-9a-fA-F]{6})\s*;/g)) tokens[name as string] = (value as string).toLowerCase();
  return tokens;
}

const root = blockOf(css, ':root {');
const darkOverrides = colorTokens(blockOf(blockOf(css, '@media (prefers-color-scheme: dark)').body, ':root {').body);
const light: Tokens = colorTokens(root.body);
const dark: Tokens = { ...light, ...darkOverrides };

interface Pair {
  readonly use: string;
  readonly fg: string;
  readonly bg: string;
  readonly least: number;
}

/** Text is held to 4.5:1 and the edge of a control, a focus ring and a state mark to 3:1 (WCAG 2.2: 1.4.3, 1.4.11, 2.4.13). */
const PAIRS: readonly Pair[] = [
  { use: 'body text on the page', fg: 'ink', bg: 'bg', least: 4.5 },
  { use: 'body text on a surface', fg: 'ink', bg: 'surface', least: 4.5 },
  { use: 'secondary text on the page (status, help, legend, microphone off)', fg: 'muted', bg: 'bg', least: 4.5 },
  { use: 'secondary text on a surface (the how-it-was-said mark, an empty transcript)', fg: 'muted', bg: 'surface', least: 4.5 },
  { use: 'the label of a filled button', fg: 'accent-ink', bg: 'accent', least: 4.5 },
  { use: 'the label of the talk button while it is held', fg: 'surface', bg: 'live', least: 4.5 },
  { use: 'the tutor\u2019s name in the transcript', fg: 'tutor', bg: 'surface', least: 4.5 },
  { use: 'the microphone\u2019s words while it is open', fg: 'live', bg: 'bg', least: 4.5 },
  { use: 'a problem with what was typed', fg: 'problem', bg: 'bg', least: 4.5 },
  { use: 'a notice', fg: 'notice-ink', bg: 'notice', least: 4.5 },
  { use: 'the edge of a field or a button, against the page', fg: 'line', bg: 'bg', least: 3 },
  { use: 'the edge of a field or a button, against what it holds', fg: 'line', bg: 'surface', least: 3 },
  { use: 'the edge of a notice', fg: 'line', bg: 'notice', least: 3 },
  { use: 'the focus ring, against the page', fg: 'focus', bg: 'bg', least: 3 },
  { use: 'the focus ring, against a surface', fg: 'focus', bg: 'surface', least: 3 },
  { use: 'a filled button, against the page', fg: 'accent', bg: 'bg', least: 3 },
  { use: 'the ring of the open microphone, against the page', fg: 'live', bg: 'bg', least: 3 },
  { use: 'the dot that says the tutor speaks, against the page', fg: 'tutor', bg: 'bg', least: 3 },
  { use: 'the state dot at rest, against the page', fg: 'muted', bg: 'bg', least: 3 },
];

/** The colors that carry no meaning of their own (a divider that only groups): they are checked by being named here. */
const DECORATIVE = new Set(['rule']);

describe('the colors', () => {
  it('are tokens of :root, in a light scheme and a dark one, and the dark scheme redefines every one of them', () => {
    expect(Object.keys(light).length).toBeGreaterThanOrEqual(12);
    expect(Object.keys(darkOverrides).sort()).toEqual(Object.keys(light).sort());
    expect(root.body).toMatch(/color-scheme:\s*light dark/);
  });
  it('are used only as tokens: no color is written in a rule but in :root', () => {
    const rest = css.slice(0, root.start) + css.slice(root.end);
    const withoutDark = rest.replace(blockOf(rest, '@media (prefers-color-scheme: dark)').body, '');
    expect(withoutDark).not.toMatch(/#[0-9a-fA-F]{3,8}\b|\brgba?\(|\bhsla?\(/);
  });
  it('are all checked: every token that carries meaning is in a pair below, and every pair names tokens that exist', () => {
    const named = new Set(PAIRS.flatMap((pair) => [pair.fg, pair.bg]));
    for (const token of Object.keys(light)) expect(named.has(token) || DECORATIVE.has(token), `--${token} is in no checked pair`).toBe(true);
    for (const token of named) expect(light[token], `--${token} is not defined`).toBeDefined();
  });
  for (const [scheme, tokens] of [['light', light], ['dark', dark]] as const) {
    it(`meet WCAG 2.2 level AA in the ${scheme} scheme (4.5:1 for text, 3:1 for the edge of a control, a focus ring and a state)`, () => {
      const failures = PAIRS.flatMap((pair) => {
        const ratio = contrast(tokens[pair.fg] as string, tokens[pair.bg] as string);
        return ratio >= pair.least ? [] : [`${pair.use}: --${pair.fg} on --${pair.bg} is ${ratio.toFixed(2)}:1, wanted ${pair.least}:1`];
      });
      expect(failures).toEqual([]);
    });
  }
  it('use no custom property that is not defined', () => {
    const defined = new Set([...css.matchAll(/--([a-z-]+)\s*:/g)].map((m) => m[1]));
    const used = [...css.matchAll(/var\(--([a-z-]+)/g)].map((m) => m[1] as string);
    expect(used.length).toBeGreaterThan(20);
    expect(used.filter((name) => !defined.has(name))).toEqual([]);
  });
});

// --- the stylesheet's other promises -----------------------------------------------------------------------------------------

describe('the stylesheet', () => {
  it('keeps every animation and transition inside prefers-reduced-motion: no-preference, so that none runs for a learner who has asked for less', () => {
    const motion = blockOf(css, '@media (prefers-reduced-motion: no-preference)');
    const outside = css.slice(0, motion.start) + css.slice(motion.end);
    expect(outside).not.toMatch(/\banimation(?:-[a-z-]+)?\s*:|\btransition(?:-[a-z-]+)?\s*:|@keyframes|scroll-behavior\s*:\s*smooth/);
    expect(motion.body).toMatch(/animation:/); // and there is motion to turn off
    expect(motion.body).toMatch(/@keyframes/);
    expect(motion.body).toMatch(/transition:/);
  });
  it('moves nothing fast or often: the one animation is slow, and only the state dot and the level ring move', () => {
    const motion = blockOf(css, '@media (prefers-reduced-motion: no-preference)').body;
    const durations = [...motion.matchAll(/(\d+(?:\.\d+)?)(ms|s)\b/g)].map((m) => Number(m[1]) * (m[2] === 's' ? 1000 : 1));
    expect(durations.length).toBeGreaterThan(0);
    expect(Math.min(...durations)).toBeGreaterThanOrEqual(80);
    const selectors = [...motion.matchAll(/([^{}]+)\{[^{}]*(?:animation|transition)[^{}]*\}/g)].map((m) => (m[1] as string).trim());
    expect(selectors.join(' ')).not.toMatch(/button|\.talk|\.stop|\.send|textarea|\.transcript|\.turn|\.notice/); // nothing the learner reads or presses moves
    expect(motion).toMatch(/iteration-count|infinite/); // it is the breathing of a dot
    expect(motion).not.toMatch(/translate|rotate|skew|flash|blink/);
  });
  it('asks for targets of at least 44 px and applies them to everything that is pressed', () => {
    expect(Number(/--target:\s*(\d+)px/.exec(css)?.[1])).toBeGreaterThanOrEqual(44);
    const pressed = rule('.primary,\n.talk,\n.stop,\n.send,\n.toggle');
    expect(pressed).toMatch(/min-width:\s*var\(--target\)/);
    expect(pressed).toMatch(/min-height:\s*var\(--target\)/);
    expect(rule('.window label')).toMatch(/min-height:\s*var\(--target\)/);
    expect(rule('.typed textarea')).toMatch(/min-height:\s*calc\(var\(--target\)/);
    expect(rule('.status-row')).toMatch(/min-height:\s*var\(--target\)/);
  });
  it('has a visible focus ring of at least 2 px on everything that takes the keyboard, in the focus color', () => {
    const ring = rule(':focus-visible');
    expect(Number(/outline:\s*(\d+)px solid var\(--focus\)/.exec(ring)?.[1])).toBeGreaterThanOrEqual(2);
    expect(ring).toMatch(/outline-offset:\s*\d+px/);
    expect(css).not.toMatch(/outline\s*:\s*(?:none|0)\b/);
  });
  it('is one column that fills the screen, with the conversation taking what the controls leave: the transcript scrolls inside the page, and a screen too short for it scrolls the page and not the transcript away', () => {
    const screen = rule('.screen');
    expect(screen).toMatch(/min-height:\s*100dvh/);
    expect(screen).not.toMatch(/(?<![-\w])height:/); // the page grows with its content: no fixed height that would cut the controls off
    expect(screen).toMatch(/max-width:\s*\d+(?:\.\d+)?rem/);
    expect(screen).toMatch(/flex-direction:\s*column/);
    expect(screen).toMatch(/margin:\s*0 auto/);
    expect(screen).toMatch(/env\(safe-area-inset-top\)/);
    const transcript = rule('.transcript');
    expect(transcript).toMatch(/overflow-y:\s*auto/);
    expect(transcript).toMatch(/flex:\s*1 1 0/);
    expect(Number(/min-height:\s*(\d+(?:\.\d+)?)rem/.exec(transcript)?.[1])).toBeGreaterThanOrEqual(6); // never squeezed to nothing
    expect(transcript).toMatch(/user-select:\s*text/); // what was said can be selected and copied by hand
    expect(rule('.turn')).toMatch(/overflow-wrap:\s*anywhere/); // a long word never widens the page
    expect(rule('.turn')).toMatch(/white-space:\s*pre-wrap/); // the learner's line breaks stay
  });
  it('reflows at a width of 320 px: nothing is wider than a phone, and the controls wrap or stack', () => {
    const widths = [...css.matchAll(/(?<![-\w])(?:min-)?width:\s*(\d+)px/g)].map((m) => Number(m[1]));
    expect(Math.max(...widths)).toBeLessThanOrEqual(160);
    expect(rule('.controls')).toMatch(/flex-wrap:\s*wrap/);
    expect(rule('.typed-row')).toMatch(/display:\s*flex/);
    const small = blockOf(css, '@media (max-width: 30rem)').body;
    expect(small).toMatch(/\.typed-row\s*\{[^}]*flex-direction:\s*column/);
    expect(small).toMatch(/\.screen\s*\{[^}]*gap:\s*8px/); // and a phone spends less of its height on space
  });
  it('sizes text relative to the learner\u2019s own setting: no font size in px, none under 0.85 rem, and the base is not overridden', () => {
    expect(css).not.toMatch(/font-size:\s*\d+(?:\.\d+)?px/);
    const sizes = [...css.matchAll(/font-size:\s*(\d+(?:\.\d+)?)rem/g)].map((m) => Number(m[1]));
    expect(sizes.length).toBeGreaterThan(0);
    expect(Math.min(...sizes)).toBeGreaterThanOrEqual(0.85);
    expect(root.body).toMatch(/font-size:\s*100%/);
    expect(root.body).toMatch(/line-height:\s*1\.5/);
  });
  it('uses the system\u2019s own type and no font file: one stack of system fonts, no named face that would need to be shipped', () => {
    const stack = /font-family:\s*([^;]+);/.exec(root.body)?.[1] ?? '';
    expect(stack).toMatch(/^system-ui/);
    expect(stack).toMatch(/sans-serif\s*$/);
    expect(css).not.toMatch(/@font-face|Noto Sans KR|Apple SD Gothic|Malgun|Nanum|Gothic/);
  });
  it('lets the finger work the talk button without the long-press menu, the text selection or the double-tap zoom', () => {
    const talk = rule('.talk');
    expect(talk).toMatch(/touch-action:\s*none/);
    expect(talk).toMatch(/user-select:\s*none/);
    expect(talk).toMatch(/-webkit-touch-callout:\s*none/);
    expect(css).not.toMatch(/user-select:\s*none[^}]*\}[^]*\.transcript/); // and nothing else is unselectable: the transcript can be copied by hand
  });
  it('tells a state by more than a color: the dot changes shape, the words say it, and the open microphone is a ring and a pictogram', () => {
    for (const activity of ['listening', 'thinking', 'speaking']) expect(css).toContain(`[data-activity='${activity}'] .dot`);
    expect(css).toMatch(/\[data-activity='thinking'\] \.dot\s*\{[^}]*box-shadow:\s*inset/); // a ring, where the others are solid
    expect(css).toMatch(/\.mic\[data-open='true'\] \.mic-ring::before\s*\{[^}]*border-color:\s*var\(--live\)/);
    expect(css).toMatch(/\.talk\[aria-pressed='true'\]/);
    expect(css).toMatch(/\.icon-slash/); // the crossed-out microphone of a closed one
  });
  it('draws no character, no picture card and no stage: nothing of the earlier screen is left', () => {
    expect(css).not.toMatch(/\.character|\.mouth|\.picture|\.stage|\.pose|--touch\b|96px|grid-template-rows|orientation:\s*portrait|@media \(pointer/);
    expect(css).not.toMatch(/\bchild|tablet|kid/i);
  });
  it('references no file, font or address', () => {
    expect(css).not.toMatch(/@import|url\s*\(|@font-face|https?:|data:/i);
  });
  it('has no rule that hides what a screen reader should read, and no content generated from text', () => {
    expect(css).not.toMatch(/display:\s*none|visibility:\s*hidden|clip-path|clip:\s*rect|text-indent:\s*-/);
    expect(css.match(/(?<![-\w])content:\s*[^;]+;/g)).toEqual(["content: '';"]); // the ring only: no words are generated by the stylesheet
  });
});
