#!/usr/bin/env node
/**
 * Dependency Rule 4 (constitution): shipped dependencies have permissive licences. This walks the installed npm closure of
 * `web/` (production and development: everything under `node_modules`, nested copies included) and fails on any licence
 * outside the list below, and on any package whose licence is unknown.
 *
 *   node tools/check-licences.mjs                 # check ./node_modules, print a summary, exit 1 on a problem
 *   node tools/check-licences.mjs --root <dir>    # check <dir>/node_modules (the tests use it on invented packages)
 *   node tools/check-licences.mjs --json          # the same, as JSON on stdout
 *
 * A licence is an SPDX expression: `A OR B` passes when either does, `A AND B` when both do, `A WITH exception` as `A`
 * (an exception only relaxes a licence). The legacy forms `{ "type": ... }` and `"licenses": [...]` (any of them) are read.
 * Exit status: 0 ok, 1 a licence outside the list or unknown, 2 nothing installed to check.
 */

import { existsSync, lstatSync, readdirSync, readFileSync, realpathSync, statSync } from 'node:fs';
import { dirname, join, resolve } from 'node:path';
import { fileURLToPath, pathToFileURL } from 'node:url';

export const ALLOWED = Object.freeze([
  'MIT',
  'Apache-2.0',
  'BSD-2-Clause',
  'BSD-3-Clause',
  'ISC',
  '0BSD',
  'CC0-1.0',
  'BlueOak-1.0.0',
  'MPL-2.0',
  'Python-2.0',
]);

// --- SPDX expressions ----------------------------------------------------------------------------------------------------

function tokenize(text) {
  return text.match(/\(|\)|[^\s()]+/g) ?? [];
}

/** Whether the expression passes: OR binds loosest, then AND, then WITH. Throws on an expression that is not well formed. */
export function expressionAllowed(text, allowed = ALLOWED) {
  if (typeof text !== 'string' || text.trim() === '') throw new Error('the expression is empty');
  const known = new Set(allowed.map((id) => id.toLowerCase()));
  const tokens = tokenize(text);
  let at = 0;
  const peek = () => tokens[at];
  const take = () => tokens[at++];
  const isOperator = (token, word) => token !== undefined && token.toUpperCase() === word;

  function parseOr() {
    let value = parseAnd();
    while (isOperator(peek(), 'OR')) {
      take();
      const right = parseAnd();
      value = value || right;
    }
    return value;
  }
  function parseAnd() {
    let value = parseWith();
    while (isOperator(peek(), 'AND')) {
      take();
      const right = parseWith();
      value = value && right;
    }
    return value;
  }
  function parseWith() {
    const value = parseAtom();
    if (isOperator(peek(), 'WITH')) {
      take();
      const exception = take();
      if (exception === undefined || exception === '(' || exception === ')') throw new Error('WITH needs an exception');
    }
    return value;
  }
  function parseAtom() {
    const token = take();
    if (token === undefined) throw new Error('the expression ends too soon');
    if (token === '(') {
      const value = parseOr();
      if (take() !== ')') throw new Error('a parenthesis is not closed');
      return value;
    }
    if (token === ')' || ['AND', 'OR', 'WITH'].includes(token.toUpperCase())) throw new Error('an operator is out of place');
    const id = token.endsWith('+') ? token.slice(0, -1) : token; // "or later" does not change what the licence is
    return known.has(id.toLowerCase());
  }

  const value = parseOr();
  if (at !== tokens.length) throw new Error('the expression has something left over');
  return value;
}

// --- reading a package's licence -------------------------------------------------------------------------------------------

/** The SPDX expression a package.json declares, or null when it declares none that can be read. */
export function licenceExpression(manifest) {
  const one = (value) => (typeof value === 'string' ? value : value && typeof value.type === 'string' ? value.type : null);
  const single = one(manifest.license);
  if (single !== null) return single;
  if (Array.isArray(manifest.licenses) && manifest.licenses.length > 0) {
    const parts = manifest.licenses.map(one);
    if (parts.every((part) => part !== null)) return parts.map((part) => `(${part})`).join(' OR ');
  }
  return null;
}

/** Every installed package under `nodeModules`, nested copies included (a link that leads back to where it came from is not followed). */
export function installedPackages(nodeModules) {
  const found = [];
  const walk = (dir, ancestors) => {
    let entries;
    try {
      entries = readdirSync(dir, { withFileTypes: true });
    } catch {
      return;
    }
    for (const entry of entries) {
      if (entry.name.startsWith('.')) continue; // .bin, .cache, .vite, .package-lock.json
      const path = join(dir, entry.name);
      let real;
      try {
        real = realpathSync(path);
        if (!statSync(path).isDirectory()) continue;
      } catch {
        continue;
      }
      if (ancestors.includes(real)) continue;
      if (entry.name.startsWith('@')) {
        walk(path, [...ancestors, real]); // a scope holds packages
        continue;
      }
      const manifestPath = join(path, 'package.json');
      if (existsSync(manifestPath)) {
        let manifest = {};
        try {
          manifest = JSON.parse(readFileSync(manifestPath, 'utf8'));
        } catch {
          manifest = {};
        }
        found.push({ name: typeof manifest.name === 'string' ? manifest.name : entry.name, version: String(manifest.version ?? '?'), path, manifest });
      }
      const nested = join(path, 'node_modules');
      if (existsSync(nested) && lstatSync(nested).isDirectory()) walk(nested, [...ancestors, real]);
    }
  };
  walk(nodeModules, []);
  return found;
}

export function checkClosure(root, allowed = ALLOWED) {
  const nodeModules = join(root, 'node_modules');
  if (!existsSync(nodeModules)) return null;
  const packages = installedPackages(nodeModules);
  const licences = {};
  const problems = [];
  for (const pkg of packages) {
    const expression = licenceExpression(pkg.manifest);
    const label = expression ?? '(none)';
    licences[label] = (licences[label] ?? 0) + 1;
    if (expression === null) {
      problems.push({ name: pkg.name, version: pkg.version, licence: label, reason: 'no licence is declared' });
      continue;
    }
    let ok = false;
    try {
      ok = expressionAllowed(expression, allowed);
    } catch {
      problems.push({ name: pkg.name, version: pkg.version, licence: label, reason: 'the licence is not an SPDX expression' });
      continue;
    }
    if (!ok) problems.push({ name: pkg.name, version: pkg.version, licence: label, reason: 'the licence is not on the list' });
  }
  return { packages: packages.length, licences, problems };
}

// --- the command ------------------------------------------------------------------------------------------------------------------

function main(argv) {
  const rootAt = argv.indexOf('--root');
  const root = resolve(rootAt >= 0 ? (argv[rootAt + 1] ?? '.') : join(dirname(fileURLToPath(import.meta.url)), '..'));
  const result = checkClosure(root);
  if (result === null) {
    console.error('nothing is installed to check: run `npm ci` in web/ first');
    return 2;
  }
  if (argv.includes('--json')) {
    console.log(JSON.stringify(result));
  } else {
    const summary = Object.entries(result.licences).sort(([, a], [, b]) => b - a).map(([licence, count]) => `${licence} ${count}`).join(', ');
    console.log(`${result.packages} packages: ${summary}`);
    console.log(`allowed: ${ALLOWED.join(', ')}`);
    for (const problem of result.problems) console.error(`NOT ALLOWED ${problem.name}@${problem.version}: ${problem.licence} (${problem.reason})`);
    console.log(result.problems.length === 0 ? 'ok: every licence is on the list' : `${result.problems.length} package(s) outside Dependency Rule 4`);
  }
  return result.problems.length === 0 ? 0 : 1;
}

if (process.argv[1] !== undefined && import.meta.url === pathToFileURL(resolve(process.argv[1])).href) {
  process.exit(main(process.argv.slice(2)));
}
