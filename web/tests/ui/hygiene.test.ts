import { readdirSync, readFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import { join, relative } from 'node:path';
import ts from 'typescript';
import { describe, expect, it } from 'vitest';

/**
 * What the talk screen may and may not do, checked on the sources themselves: it speaks to its own gateway and nothing
 * else, keeps nothing (no storage, no cache, no cookie, no clipboard, no file: the transcript is the page's memory and is gone
 * with the page, VOX-D18), writes nothing to a console, shows no string that is not in the message catalog, asks for the
 * microphone in one place and for nothing but audio, and runs nothing it did not ship.
 * (The camera is checked by `tests/unit/vision/test_gate_closed.py`, which scans every file of `web/`.)
 */

const ROOT = fileURLToPath(new URL('../../', import.meta.url));
const SRC = join(ROOT, 'src');

/** The talk screen's own sources. The family portal (`src/portal/`) is another page of this package, with another job and rule set of its own
 *  (`tests/portal/hygiene.test.ts`): they speak to their own servers with `fetch`, which the talk screen never does. */
function sourceFiles(dir: string): string[] {
  return (readdirSync(dir, { recursive: true }) as string[])
    .filter((f) => /\.(ts|tsx)$/.test(f) && !['portal'].includes(f.split(/[\\/]/)[0] ?? ''))
    .map((f) => join(dir, f))
    .sort();
}

/** The code of a file without its comments, which may name the very things the code must not do. */
function code(file: string): string {
  const source = ts.createSourceFile(file, readFileSync(file, 'utf8'), ts.ScriptTarget.Latest, true, file.endsWith('x') ? ts.ScriptKind.TSX : ts.ScriptKind.TS);
  return ts.createPrinter({ removeComments: true }).printFile(source);
}

const FILES = sourceFiles(SRC);
const rel = (file: string): string => relative(ROOT, file).split('\\').join('/');
const scan = (pattern: RegExp, allowed: (file: string) => boolean = () => false): string[] =>
  FILES.filter((file) => !allowed(rel(file))).flatMap((file) => (pattern.test(code(file)) ? [rel(file)] : []));

describe('the sources are found', () => {
  it('scans the whole of src, so that none of the checks below passes by scanning nothing', () => {
    expect(FILES.length).toBeGreaterThan(20);
    for (const file of ['src/audio/microphone.ts', 'src/ui/TalkScreen.tsx', 'src/ui/TypedInput.tsx', 'src/ui/Transcript.tsx', 'src/screen/transcript.ts']) expect(FILES.map(rel)).toContain(file);
  });
  it('holds nothing of the earlier screen: no character, no picture card, no display message', () => {
    expect(FILES.map(rel).filter((file) => /Character|PictureCard|picture/i.test(file))).toEqual([]);
    expect(scan(/PICTURE_PATH|PictureCard|Character|DisplayMessage|languages_detected|['"]display['"]/)).toEqual([]);
  });
});

describe('the only address is the gateway\u2019s', () => {
  it('opens a network connection in one place, once: the browser environment of the session', () => {
    const pattern = /new\s+WebSocket\s*\(/g;
    const hits = FILES.flatMap((file) => (code(file).match(pattern) ?? []).map(() => rel(file)));
    expect(hits).toEqual(['src/client/browser.ts']);
  });
  it('uses no other way to reach the network', () => {
    expect(scan(/\bfetch\s*\(|\bXMLHttpRequest\b|\bsendBeacon\b|\bEventSource\b|\bimportScripts\b|\bWebTransport\b|\bRTCPeerConnection\b|\bnew\s+Worker\b|\bSharedWorker\b|\bserviceWorker\b/)).toEqual([]);
  });
  it('names no address: no scheme, no host', () => {
    expect(scan(/\b(?:https?|wss?|ftp):\/\//i)).toEqual([]);
    expect(readFileSync(join(ROOT, 'index.html'), 'utf8')).not.toMatch(/(?:https?|wss?):\/\//i);
    expect(readFileSync(join(ROOT, 'src/styles.css'), 'utf8')).not.toMatch(/(?:https?|wss?):\/\//i);
  });
});

describe('the page keeps nothing', () => {
  it('uses no storage, no cache and no cookie', () => {
    expect(scan(/\blocalStorage\b|\bsessionStorage\b|\bindexedDB\b|\bcaches\b|\bdocument\.cookie\b|\bopenDatabase\b|\bnavigator\.storage\b|\bFileSystemHandle\b|\bshowSaveFilePicker\b/)).toEqual([]);
  });
  it('writes nothing to a console', () => {
    expect(scan(/\bconsole\s*\./)).toEqual([]);
  });
  it('downloads and records nothing', () => {
    expect(scan(/\bMediaRecorder\b|\bURL\.createObjectURL\b|\bBlob\b|\bdownload\b/)).toEqual([]);
  });
  it('puts nothing on the clipboard and reads nothing from it: a pasted message is told from a typed one by the paste event alone', () => {
    expect(scan(/\bnavigator\.clipboard\b|\bClipboardItem\b|\bexecCommand\b|\bclipboardData\b|\bdataTransfer\b|\bwindow\.print\b|\bprint\s*\(/)).toEqual([]);
  });
  it('keeps the transcript in one array in memory, and no module but the controller\u2019s own keeps it', () => {
    expect(scan(/\bnew\s+(?:Map|Set|WeakMap)\b[^;]*\btranscript\b/i, (file) => file === 'src/screen/transcript.ts')).toEqual([]);
    expect(scan(/\bwindow\.name\b|\bhistory\.pushState\b|\bBroadcastChannel\b|\bopener\b|\bparent\.postMessage\b/)).toEqual([]);
    expect(scan(/\bpostMessage\s*\(/, (file) => file === 'src/audio/capture.worklet.ts')).toEqual([]); // the worklet hands its own frames to the page, nothing else sends a message
  });
});

describe('the page runs only what it shipped', () => {
  it('builds no code from text and no markup from strings', () => {
    expect(scan(/\beval\s*\(|\bnew\s+Function\b|\binnerHTML\b|\bouterHTML\b|\binsertAdjacentHTML\b|\bdangerouslySetInnerHTML\b|\bdocument\.write\b|\bsetTimeout\s*\(\s*['"`]/)).toEqual([]);
  });
  it('has an index with no inline script, no inline style and no event attribute', () => {
    const html = readFileSync(join(ROOT, 'index.html'), 'utf8');
    const scripts = html.match(/<script\b[^>]*>/gi) ?? [];
    expect(scripts.length).toBe(1);
    expect(scripts[0]).toMatch(/type="module"/);
    expect(scripts[0]).toMatch(/src="\/src\/main\.tsx"/);
    expect(html).not.toMatch(/<script\b[^>]*>\s*[^<\s]/); // no body
    expect(html).not.toMatch(/<style\b|\sstyle\s*=|\son[a-z]+\s*=|javascript:/i);
  });
  it('has a stylesheet that imports nothing and references no file or font', () => {
    const css = readFileSync(join(ROOT, 'src/styles.css'), 'utf8');
    expect(css).not.toMatch(/@import|url\s*\(|@font-face/i);
  });
});

describe('the microphone is asked for in one place, and for audio only', () => {
  const call = new RegExp('getUser' + 'Media\\s*\\(', 'g');
  it('has one request, in the microphone module', () => {
    const hits = FILES.flatMap((file) => (code(file).match(call) ?? []).map(() => rel(file)));
    expect(hits).toEqual(['src/audio/microphone.ts']);
  });
  it('writes the request as a literal that names audio, with the browser\u2019s echo cancellation, noise suppression and gain', () => {
    const text = code(join(SRC, 'audio/microphone.ts'));
    const at = text.search(call);
    const argument = text.slice(text.indexOf('(', at) + 1, text.indexOf(')', at));
    expect(argument.trim().startsWith('{')).toBe(true);
    expect(argument).toMatch(/audio:\s*\{/);
    for (const constraint of ['echoCancellation: true', 'noiseSuppression: true', 'autoGainControl: true']) expect(argument).toContain(constraint);
    expect(argument).not.toMatch(/vid/i);
  });
  it('lists no devices and reads no track but the audio ones', () => {
    expect(scan(new RegExp('enumerate' + 'Devices|get' + 'Video' + 'Tracks|display' + 'Media|Image' + 'Capture|capture' + 'Stream', 'i'))).toEqual([]);
  });
});

// --- no string that is not in the catalog -----------------------------------------------------------------------------------

const HUMAN_ATTRIBUTES = new Set(['aria-label', 'aria-description', 'aria-roledescription', 'aria-valuetext', 'title', 'alt', 'placeholder', 'label']);

/** The places in a TSX file where a person would read a string that the component wrote itself. */
function hardCodedText(file: string, source: string): string[] {
  const tree = ts.createSourceFile(file, source, ts.ScriptTarget.Latest, true, ts.ScriptKind.TSX);
  const found: string[] = [];
  const isText = (node: ts.Node | undefined): boolean => node !== undefined && (ts.isStringLiteral(node) || ts.isNoSubstitutionTemplateLiteral(node) || ts.isTemplateExpression(node)) && !(ts.isStringLiteral(node) && node.text === '');
  const visit = (node: ts.Node): void => {
    if (ts.isJsxText(node) && node.text.trim() !== '') found.push('text between tags');
    if (ts.isJsxAttribute(node) && HUMAN_ATTRIBUTES.has(node.name.getText(tree))) {
      const value = node.initializer;
      if (value !== undefined && (isText(value) || (ts.isJsxExpression(value) && isText(value.expression)))) found.push(`the ${node.name.getText(tree)} attribute`);
    }
    if (ts.isJsxExpression(node) && (ts.isJsxElement(node.parent) || ts.isJsxFragment(node.parent)) && isText(node.expression)) found.push('a string between tags');
    ts.forEachChild(node, visit);
  };
  visit(tree);
  return found;
}

describe('no string is written in a component', () => {
  it('finds none in any component', () => {
    const problems = FILES.filter((file) => file.endsWith('.tsx')).flatMap((file) => hardCodedText(file, readFileSync(file, 'utf8')).map((what) => `${rel(file)}: ${what}`));
    expect(problems).toEqual([]);
  });
  it('would find one: the check is not vacuous', () => {
    expect(hardCodedText('x.tsx', 'const a = <p>Hello</p>;')).toEqual(['text between tags']);
    expect(hardCodedText('x.tsx', 'const a = <button aria-label="Start" />;')).toEqual(['the aria-label attribute']);
    expect(hardCodedText('x.tsx', "const a = <img alt={'a picture'} />;")).toEqual(['the alt attribute']);
    expect(hardCodedText('x.tsx', "const a = <p>{'hello'}</p>;")).toEqual(['a string between tags']);
    expect(hardCodedText('x.tsx', 'const a = <p>{`hello ${x}`}</p>;')).toEqual(['a string between tags']);
    expect(hardCodedText('x.tsx', 'const a = <img title="t" />;')).toEqual(['the title attribute']);
  });
  it('lets what is not text through', () => {
    expect(hardCodedText('x.tsx', 'const a = <p className="note" data-testid="x" aria-hidden="true" alt="">{catalog.x}</p>;')).toEqual([]);
    expect(hardCodedText('x.tsx', 'const a = <p aria-label={catalog.start}> {value} </p>;')).toEqual([]);
  });
});
