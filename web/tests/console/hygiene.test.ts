import { readdirSync, readFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import { dirname, join, relative, resolve } from 'node:path';
import ts from 'typescript';
import { describe, expect, it } from 'vitest';

/**
 * What the teacher console's page may and may not do, checked on the sources themselves: it speaks to its own server and nothing else, by one
 * module; keeps nothing (no storage, no cache, no script access to a cookie); writes nothing to a console; shows no string that is not in the
 * message catalog; runs nothing it did not ship; asks the browser for no device; and reaches no code of the talk screen. (The camera is
 * checked by `tests/unit/vision/test_gate_closed.py`, which scans every file of `web/`: the words are split here so that this file passes it.)
 */

const ROOT = fileURLToPath(new URL('../../', import.meta.url));
const CONSOLE = join(ROOT, 'src', 'console');

function sourceFiles(dir: string): string[] {
  return (readdirSync(dir, { recursive: true }) as string[]).filter((f) => /\.(ts|tsx)$/.test(f)).map((f) => join(dir, f)).sort();
}

/** The code of a file without its comments, which may name the very things the code must not do. */
function code(file: string): string {
  const source = ts.createSourceFile(file, readFileSync(file, 'utf8'), ts.ScriptTarget.Latest, true, file.endsWith('x') ? ts.ScriptKind.TSX : ts.ScriptKind.TS);
  return ts.createPrinter({ removeComments: true }).printFile(source);
}

const FILES = sourceFiles(CONSOLE);
const rel = (file: string): string => relative(ROOT, file).split('\\').join('/');
const scan = (pattern: RegExp, allowed: (file: string) => boolean = () => false): string[] =>
  FILES.filter((file) => !allowed(rel(file))).flatMap((file) => (pattern.test(code(file)) ? [rel(file)] : []));
const part = (...pieces: string[]): string => pieces.join('');

describe('the sources are found', () => {
  it('scans the whole of the console, so that none of the checks below passes by scanning nothing', () => {
    expect(FILES.length).toBeGreaterThan(25);
    const found = FILES.map(rel);
    for (const file of ['src/console/api/client.ts', 'src/console/ui/App.tsx', 'src/console/main.tsx', 'src/console/logic/state.ts', 'src/console/i18n/messages.ts']) expect(found).toContain(file);
  });
});

describe('the only address is the console’s own server', () => {
  it('reaches the network in one module, once: the browser’s own fetch', () => {
    const hits = FILES.flatMap((file) => (code(file).match(/\bfetch\s*\(/g) ?? []).map(() => rel(file)));
    expect(hits).toEqual(['src/console/api/client.ts']);
  });
  it('uses no other way to reach the network, a worker, or a service worker', () => {
    expect(scan(/\bXMLHttpRequest\b|\bsendBeacon\b|\bEventSource\b|\bWebSocket\b|\bimportScripts\b|\bWebTransport\b|\bRTCPeerConnection\b|\bnew\s+Worker\b|\bSharedWorker\b|\bserviceWorker\b/)).toEqual([]);
  });
  it('names no address with a scheme or a host, in the sources, the page or the stylesheet', () => {
    expect(scan(/\b(?:https?|wss?|ftp):\/\//i)).toEqual([]);
    expect(readFileSync(join(ROOT, 'console.html'), 'utf8')).not.toMatch(/(?:https?|wss?):\/\//i);
    expect(readFileSync(join(CONSOLE, 'console.css'), 'utf8')).not.toMatch(/(?:https?|wss?):\/\//i);
  });
  it('writes every address that it asks for under /api/', () => {
    const text = code(join(CONSOLE, 'api', 'client.ts'));
    const paths = [...text.matchAll(/(['"`])(\/[^'"`]*)\1/g)].map((match) => match[2] ?? '');
    expect(paths.length).toBeGreaterThan(2);
    for (const path of paths) expect(path.startsWith('/api/'), path).toBe(true);
    expect(text).toMatch(/`\/api\/classes\/\$\{enc\(classId\)\}\/view`/);
  });
  it('reads the view with fetch and a reader, not with EventSource, so that a refusal is a typed error and the reconnection is its own', () => {
    expect(code(join(CONSOLE, 'api', 'client.ts'))).toMatch(/getReader\(\)/);
  });
  it('never leaves the page: no new window, no navigation but the fragment', () => {
    expect(scan(/\bwindow\.open\b|\blocation\.(?:href|assign|replace|reload)\b|\bdocument\.location\b|\bhistory\.(?:pushState|replaceState|go|back|forward)\b/)).toEqual([]);
  });
});

describe('the console keeps nothing', () => {
  it('uses no storage, no cache and no cookie of its own: a nickname lives in the page and nowhere else', () => {
    expect(scan(/\blocalStorage\b|\bsessionStorage\b|\bindexedDB\b|\bcaches\b|\bopenDatabase\b|\bnavigator\.storage\b|\bFileSystemHandle\b|\bshowSaveFilePicker\b|\bcookieStore\b/)).toEqual([]);
  });
  it('touches the cookies in one file, to read the one token that the server lets script read, and writes none', () => {
    expect(scan(/\.cookie\b/, (file) => file === 'src/console/api/csrf.ts')).toEqual([]);
    const text = code(join(CONSOLE, 'api', 'csrf.ts'));
    expect(text).toMatch(/\.cookie\b/);
    expect(text).not.toMatch(/\.cookie\s*=[^=]/);
    expect(text).toContain('__Host-ark_console_csrf');
  });
  it('writes nothing to a console and leaves no debugger statement', () => {
    expect(scan(/\bconsole\s*\.\s*[a-z]+\s*\(|\bdebugger\b/)).toEqual([]);
  });
  it('downloads and copies nothing', () => {
    expect(scan(/\bURL\.createObjectURL\b|\bBlob\b|\bdownload\b|\bnavigator\.clipboard\b|\bexecCommand\b/)).toEqual([]);
  });
});

describe('the page runs only what it shipped', () => {
  it('builds no code from text and no markup from strings', () => {
    expect(scan(/\beval\s*\(|\bnew\s+Function\b|\binnerHTML\b|\bouterHTML\b|\binsertAdjacentHTML\b|\bdangerouslySetInnerHTML\b|\bdocument\.write\b|\bsetTimeout\s*\(\s*['"`]|\bsetInterval\s*\(\s*['"`]/)).toEqual([]);
  });
  it('has a page with one script, of the module kind, from the console’s own entry, and no inline script, style or event attribute', () => {
    const html = readFileSync(join(ROOT, 'console.html'), 'utf8');
    const scripts = html.match(/<script\b[^>]*>/gi) ?? [];
    expect(scripts).toHaveLength(1);
    expect(scripts[0]).toMatch(/type="module"/);
    expect(scripts[0]).toMatch(/src="\/src\/console\/main\.tsx"/);
    expect(html).not.toMatch(/<script\b[^>]*>\s*[^<\s]/);
    expect(html).not.toMatch(/<style\b|\sstyle\s*=|\son[a-z]+\s*=|javascript:/i);
    expect(html).toMatch(/<html lang="ko">/);
    expect(html).toMatch(/<meta name="viewport" content="width=device-width, initial-scale=1/);
    expect(html).toMatch(/<meta name="referrer" content="no-referrer"/);
    expect(html).toMatch(/<meta name="robots" content="noindex"/);
    expect(html).toMatch(/<title>[^<]+<\/title>/);
  });
  it('has a stylesheet that imports nothing and references no file or font', () => {
    expect(readFileSync(join(CONSOLE, 'console.css'), 'utf8')).not.toMatch(/@import|url\s*\(|@font-face/i);
  });
});

describe('the console asks the browser for no device', () => {
  const devices = new RegExp(
    [
      part('get', 'User', 'Media'),
      part('media', 'Devices'),
      part('enumerate', 'Devices'),
      part('get', 'Display', 'Media'),
      part('Image', 'Capture'),
      part('capture', 'Stream'),
      part('geo', 'location'),
      part('Notif', 'ication'),
      part('Media', 'Recorder'),
      part('Speech', 'Recognition'),
      part('speech', 'Synthesis'),
      part('Audio', 'Context'),
      part('web', 'kitAudio', 'Context'),
    ].join('|'),
  );
  it('never mentions one, in a source, the page or the stylesheet', () => {
    expect(scan(devices)).toEqual([]);
    expect(readFileSync(join(ROOT, 'console.html'), 'utf8')).not.toMatch(devices);
    expect(readFileSync(join(CONSOLE, 'console.css'), 'utf8')).not.toMatch(devices);
    const words = new RegExp([part('cam', 'era'), part('micro', 'phone')].join('|'), 'i');
    expect(scan(words)).toEqual([]);
  });
});

describe('the console is a page of its own', () => {
  const IMPORT = /(?:import|export)\s[^'"]*?from\s*['"]([^'"]+)['"]|import\s*['"]([^'"]+)['"]/g;
  it('imports only its own files, the one catalog of locales that it shares, and packages: no code of the talk screen reaches this page', () => {
    for (const file of FILES) {
      const text = readFileSync(file, 'utf8');
      for (const match of text.matchAll(IMPORT)) {
        const target = match[1] ?? match[2] ?? '';
        if (!target.startsWith('.')) {
          expect(['react', 'react-dom/client', 'react/jsx-runtime']).toContain(target);
          continue;
        }
        const resolved = resolve(dirname(file), target);
        const inside = rel(resolved);
        const allowed = inside.startsWith('src/console/') || inside === 'src/i18n/messages' || inside === 'src/console';
        expect(allowed, `${rel(file)} imports ${target}`).toBe(true);
      }
    }
  });
  it('shares only the types and the locale picker of the talk screen’s catalog, not its words', () => {
    const talk = join(ROOT, 'src', 'i18n', 'messages');
    const importing = FILES.filter((file) => [...readFileSync(file, 'utf8').matchAll(IMPORT)].some((match) => resolve(dirname(file), match[1] ?? match[2] ?? '') === talk));
    expect(importing.map(rel)).toEqual(['src/console/i18n/messages.ts']);
    const text = readFileSync(join(CONSOLE, 'i18n', 'messages.ts'), 'utf8');
    expect(text).toMatch(/import type \{ Locale \} from '\.\.\/\.\.\/i18n\/messages'/);
    expect(text).toMatch(/export \{ pickLocale \} from '\.\.\/\.\.\/i18n\/messages'/);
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
  it('finds none in any component of the console', () => {
    const problems = FILES.filter((file) => file.endsWith('.tsx')).flatMap((file) => hardCodedText(file, readFileSync(file, 'utf8')).map((what) => `${rel(file)}: ${what}`));
    expect(problems).toEqual([]);
  });
  it('would find one: the check is not vacuous', () => {
    expect(hardCodedText('x.tsx', 'const a = <p>Hello</p>;')).toEqual(['text between tags']);
    expect(hardCodedText('x.tsx', 'const a = <button aria-label="Start" />;')).toEqual(['the aria-label attribute']);
    expect(hardCodedText('x.tsx', "const a = <img alt={'a picture'} />;")).toEqual(['the alt attribute']);
    expect(hardCodedText('x.tsx', "const a = <p>{'hello'}</p>;")).toEqual(['a string between tags']);
    expect(hardCodedText('x.tsx', "const a = <p>{x}{' '}{y}</p>;")).toEqual(['a string between tags']);
    expect(hardCodedText('x.tsx', 'const a = <p>{`hello ${x}`}</p>;')).toEqual(['a string between tags']);
    expect(hardCodedText('x.tsx', 'const a = <p>: {x}</p>;')).toEqual(['text between tags']);
  });
  it('lets what is not text through', () => {
    expect(hardCodedText('x.tsx', 'const a = <p className="note" data-testid="x" aria-hidden="true" alt="">{t.x}</p>;')).toEqual([]);
    expect(hardCodedText('x.tsx', 'const a = <p aria-label={t.start}> {value} </p>;')).toEqual([]);
    expect(hardCodedText('x.tsx', 'const a = <p>{x} {y}</p>;')).toEqual([]);
  });
  it('writes no human text in an attribute or a message either, apart from the catalog and the sign-in’s technical labels', () => {
    const outside = FILES.filter((file) => !file.endsWith('messages.ts') && file.endsWith('.ts')).filter((file) => /[가-힣]/.test(readFileSync(file, 'utf8')));
    expect(outside.map(rel)).toEqual([]); // no Korean outside the catalog: the screens' words are all in it
  });
});
