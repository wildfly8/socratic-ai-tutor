"""The web client keeps no learner data in the browser (specs/009-platform PLT-P2 A9; T102).

A learner who signs out on a shared browser, and a second account that signs in on it, must find nothing of the first one: the credential is a
cookie that the server sets and clears (`HttpOnly`, `__Host-`), and the pages hold what they show in memory only. Nothing in `web/src` may
therefore use a store that survives the page: Web Storage (`localStorage`, `sessionStorage`), IndexedDB (`indexedDB` and its `IDB*` types,
`openDatabase`), a cookie written by script (`document.cookie`, `cookieStore`), the Cache API (`caches`), a service worker (`serviceWorker`)
or the origin's private file system (`navigator.storage`, `getDirectory`). The test cannot tell whether a use is for learner data, so it
refuses every use; a use that is not for learner data goes in `ALLOWED` with the reason, and an entry that no longer matches anything fails
the test as well, so that the list cannot go stale.

The scanner reads each file as the browser would (comments are not code, a string is not code) with two views of it: the code with its strings,
where a property named by a string (`window['localStorage']`) is seen, and the code without them, where a word of the user's language that
happens to be `cookie` is not. It does not run the code: a name put together at run time (`window['local' + 'Storage']`) is not seen, and that
is the browser test's (`tests/e2e/test_second_account.py`), which looks at what the browser kept after real sessions. JSX text is not parsed: a
quote in it can hide the rest of its line from the code view, never from the view with strings that the storage names are matched in.
"""

from __future__ import annotations

import re
from collections.abc import Iterator, Mapping
from dataclasses import dataclass
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
WEB = ROOT / "web"
SCANNED_SUFFIXES = (".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs", ".html")
SCANNED_PATHS = ("src", "public", "index.html", "portal.html")  # under web/: what the browser is given; tests and tools are not shipped

pytestmark = pytest.mark.invariant("PLT-P2", "unit")

# The working copy of the curated mutants (`tools/run_mutants.py`) holds `src`, `tests` and `pyproject.toml` only, so it has no `web/` to
# read and its unmodified baseline would fail the three tests of the tree as it is. A checkout that lost `web/` alone still fails them: a
# copy is told by having neither `web/` nor `tools/`. No mutant of the curated list changes `web/`, so nothing is lost there.
ONLY_IN_A_CHECKOUT = pytest.mark.skipif(
    not WEB.is_dir() and not (ROOT / "tools").is_dir(), reason="the working copy of a mutant run carries no web/ (tools/run_mutants.py COPIED)"
)


# --- the scanner ------------------------------------------------------------------------------------------------------------------


def _blank(chars: list[str], start: int, end: int) -> None:
    for k in range(start, end):
        if chars[k] != "\n":
            chars[k] = " "


class _Views:
    """`strings`: the source with its comments blanked. `code`: the same with the contents of strings, of the text parts of templates and of
    regular expressions blanked too. Both keep the length and the lines of the source."""

    REGEX_AFTER = frozenset("(,=:[!&|?{};+-*%<>~^")
    REGEX_AFTER_WORDS = frozenset({"return", "typeof", "case", "do", "else", "in", "of", "void", "delete", "throw", "yield", "await"})

    def __init__(self, source: str) -> None:
        self.s = source
        self.n = len(source)
        self.strings = list(source)
        self.code = list(source)
        self.run(0, nested=False)

    def run(self, i: int, nested: bool) -> int:
        """Code from `i`; in the `${ }` of a template, up to the brace that closes it, and the index after it."""
        s, n = self.s, self.n
        depth = 0
        previous = ""  # the last character of code that is not a space, to tell a regular expression from a division
        word = ""
        while i < n:
            c = s[i]
            if s.startswith("//", i):
                j = s.find("\n", i)
                j = n if j < 0 else j
                _blank(self.strings, i, j)
                _blank(self.code, i, j)
                i = j
                continue
            if s.startswith("/*", i):
                j = s.find("*/", i + 2)
                j = n if j < 0 else j + 2
                _blank(self.strings, i, j)
                _blank(self.code, i, j)
                i = j
                continue
            if c in "'\"":
                j = i + 1
                while j < n and s[j] != c and s[j] != "\n":
                    j += 2 if s[j] == "\\" else 1
                j = min(j, n)
                _blank(self.code, i + 1, j)
                i = j + 1 if j < n and s[j] == c else j
                previous, word = c, ""
                continue
            if c == "`":
                i = self.template(i + 1)
                previous, word = "`", ""
                continue
            if c == "/" and (previous == "" or previous in self.REGEX_AFTER or word in self.REGEX_AFTER_WORDS):
                j = i + 1
                in_class = False
                while j < n and s[j] != "\n" and (in_class or s[j] != "/"):
                    if s[j] == "\\":
                        j += 1
                    elif s[j] == "[":
                        in_class = True
                    elif s[j] == "]":
                        in_class = False
                    j += 1
                j = min(j, n)
                _blank(self.code, i + 1, j)
                i = j + 1 if j < n and s[j] == "/" else j
                previous, word = "/", ""
                continue
            if c == "{":
                depth += 1
            elif c == "}":
                if nested and depth == 0:
                    return i + 1
                depth = max(0, depth - 1)
            if c.isalnum() or c in "_$":
                word += c
            else:
                word = ""
            if not c.isspace():
                previous = c
            i += 1
        return n

    def template(self, i: int) -> int:
        """The text of a template literal from just after its opening backquote; the index after its closing one."""
        s, n = self.s, self.n
        start = i
        while i < n:
            c = s[i]
            if c == "\\":
                i += 2
            elif c == "`":
                _blank(self.code, start, i)
                return i + 1
            elif s.startswith("${", i):
                _blank(self.code, start, i)
                i = self.run(i + 2, nested=True)
                start = i
            else:
                i += 1
        _blank(self.code, start, n)
        return n


def views(source: str) -> tuple[str, str]:
    """The source as (code with its strings, code without them), comments blanked in both."""
    scanned = _Views(source)
    return "".join(scanned.strings), "".join(scanned.code)


@dataclass(frozen=True)
class Rule:
    code: str  # what the allow-list names
    patterns: tuple[tuple[re.Pattern[str], str], ...]  # (pattern, view): "strings" is the code with its strings, "code" the code without them
    why: str
    forbidden_example: str  # a snippet the rule must refuse (the self-test of the rule)


def _rule(code: str, why: str, example: str, *patterns: tuple[str, str]) -> Rule:
    return Rule(code, tuple((re.compile(pattern), view) for pattern, view in patterns), why, example)


RULES: tuple[Rule, ...] = (
    _rule("web-storage", "Web Storage keeps a value after the page: a second account on the browser reads it",
          "const kept = window.localStorage.getItem('x');", (r"\b(?:localStorage|sessionStorage|StorageEvent)\b", "strings")),
    _rule("indexeddb", "IndexedDB and WebSQL keep rows after the page", "const open = indexedDB.open('learners');",
          (r"\b(?:indexedDB|IDB(?:Factory|Database|ObjectStore|Transaction|Request|OpenDBRequest|Cursor|KeyRange|Index)|openDatabase)\b", "strings")),
    _rule("document-cookie", "a cookie that script writes can be read by script: the credential is the server's (HttpOnly)", "document.cookie = 'a=b';",
          (r"\bdocument\s*(?:\.\s*cookie\b|\[\s*['\"`]cookie['\"`]\s*\])", "strings")),
    _rule("cookie-store", "the Cookie Store API writes cookies from script", "cookieStore.set('a', 'b');",
          (r"\b(?:cookieStore|CookieStore)\b", "strings")),
    _rule("cookie-destructured", "a cookie taken out of `document` is `document.cookie`", "const { cookie } = document;",
          (r"\{[^{}]*\bcookie\b[^{}]*\}\s*=\s*(?:document|window\.document|globalThis\.document)\b", "code")),
    _rule("cache-api", "the Cache API keeps responses, which carry a learner's data", "const c = await caches.open('v1');",
          (r"\b(?:caches|CacheStorage)\b", "code"), (r"\[\s*['\"`]caches['\"`]\s*\]", "strings")),
    _rule("service-worker", "a service worker caches responses and outlives the page", "navigator.serviceWorker.register('/sw.js');",
          (r"\b(?:serviceWorker|ServiceWorker\w*)\b", "strings")),
    _rule("private-file-system", "the origin's private file system keeps files after the page", "const root = await navigator.storage.getDirectory();",
          (r"\bnavigator\s*\.\s*storage\b|\bnavigator\s*\[\s*['\"`]storage['\"`]\s*\]|\b(?:getDirectory|StorageManager)\b", "strings")),
)

# (path under web/, rule code) -> why the use is not learner data. Empty: `web/src` uses none of them (read on 2026-12-03 b).
ALLOWED: Mapping[tuple[str, str], str] = {}


@dataclass(frozen=True, order=True)
class Hit:
    path: str
    line: int
    rule: str


def scan_source(source: str) -> list[tuple[int, str]]:
    """(line, rule code) of each use of a store in the source, in order of line."""
    with_strings, code_only = views(source)
    found: set[tuple[int, str]] = set()
    for rule in RULES:
        for pattern, view in rule.patterns:
            text = with_strings if view == "strings" else code_only
            for match in pattern.finditer(text):
                found.add((text.count("\n", 0, match.start()) + 1, rule.code))
    return sorted(found)


def shipped_files(web: Path) -> Iterator[Path]:
    for name in SCANNED_PATHS:
        path = web / name
        if path.is_file():
            yield path
        elif path.is_dir():
            for found in sorted(path.rglob("*")):
                if found.is_file() and found.suffix in SCANNED_SUFFIXES:
                    yield found


def scan_tree(web: Path, allowed: Mapping[tuple[str, str], str]) -> tuple[list[Hit], list[tuple[str, str]], int]:
    """(the uses that nothing allows, the allowed entries that matched nothing, the number of files read)."""
    hits: list[Hit] = []
    used: set[tuple[str, str]] = set()
    files = 0
    for path in shipped_files(web):
        files += 1
        relative = path.relative_to(web).as_posix()
        for line, code in scan_source(path.read_text(encoding="utf-8")):
            if (relative, code) in allowed:
                used.add((relative, code))
            else:
                hits.append(Hit(relative, line, code))
    return sorted(hits), sorted(set(allowed) - used), files


# --- the tree as it is ------------------------------------------------------------------------------------------------------------


@ONLY_IN_A_CHECKOUT
def test_web_src_uses_no_store_of_the_browser_for_anything() -> None:
    hits, _stale, files = scan_tree(WEB, ALLOWED)
    assert files > 40, f"the scan would pass vacuously: it read {files} files"
    assert hits == [], "\n".join(f"web/{h.path}:{h.line}: {h.rule}: {_why(h.rule)}" for h in hits)


@ONLY_IN_A_CHECKOUT
def test_every_allowed_use_names_its_reason_and_still_exists() -> None:
    _hits, stale, _files = scan_tree(WEB, ALLOWED)
    assert stale == [], f"allowed uses that no longer exist (delete them): {stale}"
    codes = {rule.code for rule in RULES}
    for (path, code), reason in ALLOWED.items():
        assert code in codes, f"{path}: an unknown rule {code!r}"
        assert (WEB / path).is_file(), f"{path} does not exist"
        assert len(reason.split()) >= 6, f"{path} {code}: the reason must say why this is not learner data"


@ONLY_IN_A_CHECKOUT
def test_the_scan_reaches_the_files_that_talk_to_the_network_and_the_pages_that_hold_the_credential() -> None:
    read ={path.relative_to(WEB).as_posix() for path in shipped_files(WEB)}
    for must in ("src/portal/api/client.ts", "src/client/session.ts", "src/boot.ts", "src/main.tsx", "src/portal/main.tsx", "index.html", "portal.html"):
        assert must in read, f"{must} is not scanned"


def _why(code: str) -> str:
    return next(rule.why for rule in RULES if rule.code == code)


# --- the scanner on invented sources ------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("rule", RULES, ids=lambda rule: rule.code)
def test_each_rule_refuses_its_own_example_and_only_that_rule_does_not_hide_behind_another(rule: Rule) -> None:
    assert (1, rule.code) in scan_source(rule.forbidden_example)


@pytest.mark.parametrize(
    "source, code",
    [
        ("window.localStorage.setItem('k', v);", "web-storage"),
        ("globalThis.sessionStorage.clear();", "web-storage"),
        ("const { localStorage } = window;", "web-storage"),
        ("const s = window['localStorage'];", "web-storage"),
        ('const s = self["sessionStorage"];', "web-storage"),
        ("if ('indexedDB' in window) { open(); }", "indexeddb"),
        ("const db = window.indexedDB.open('x', 1);", "indexeddb"),
        ("let t: IDBTransaction;", "indexeddb"),
        ("window.openDatabase('x', '1', 'x', 1);", "indexeddb"),
        ("document.cookie = `a=${b}`;", "document-cookie"),
        ("document .\n  cookie = 'a=b';", "document-cookie"),
        ("document['cookie'] = 'a=b';", "document-cookie"),
        ('document["cookie"]', "document-cookie"),
        ("const { cookie } = document;", "cookie-destructured"),
        ("const { a, cookie: c } = window.document;", "cookie-destructured"),
        ("await cookieStore.getAll();", "cookie-store"),
        ("const c = await window.caches.open('v1');", "cache-api"),
        ("window['caches'].keys()", "cache-api"),
        ("navigator.serviceWorker.ready", "service-worker"),
        ("navigator.storage.persist();", "private-file-system"),
        ("navigator['storage'].getDirectory()", "private-file-system"),
        ("const dir = await handle.getDirectory();", "private-file-system"),
        # on the same line after a quote that is not a string (JSX text), and in a template's expression
        ("<p>Don't {localStorage.getItem('x')}</p>", "web-storage"),
        ("const t = `kept: ${localStorage.getItem('x')}`;", "web-storage"),
        ("const t = `a ${`b ${sessionStorage.length}`}`;", "web-storage"),
        ("const r = /'/g; localStorage.clear();", "web-storage"),
        ("const url = 'https://x.test'; localStorage.clear();", "web-storage"),
        ("a = b / c; document.cookie = '';", "document-cookie"),
    ],
)
def test_the_scanner_sees_a_store_however_it_is_reached(source: str, code: str) -> None:
    assert code in {found for _line, found in scan_source(source)}


@pytest.mark.parametrize(
    "source",
    [
        "// never use localStorage here",
        "/* localStorage, sessionStorage and indexedDB are not used: document.cookie is the server's */",
        "/**\n * The session is a cookie that script cannot read: not document.cookie.\n */\nconst a = 1;",
        "const text = 'We keep one cookie so that you stay signed in.';",
        'const text = "Your cookie is set by the server";',
        "const text = `a cookie ${name} and caches`;",
        "const { cookies } = response;",
        "const cached = new Map<string, number>();",
        "const cachesPerSecond = 3;",
        "const a = 1; // localStorage.clear()",
        "history.replaceState(null, '', location.pathname);",
        "const noStorage = true; const storageKey = 'x';",
        "the serviceWorkerless page",
    ],
)
def test_the_scanner_does_not_refuse_words_that_are_not_uses(source: str) -> None:
    assert scan_source(source) == []


def test_a_use_after_a_block_comment_and_before_the_next_line_is_on_its_own_line() -> None:
    source = "const a = 1;\n/* one\n   two */ const b = localStorage;\nconst c = 3;\n"
    assert scan_source(source) == [(3, "web-storage")]


def test_a_quote_in_jsx_text_hides_the_rest_of_its_line_and_no_more() -> None:
    source = "const a = <p>Don't</p>;\nconst b = localStorage;\nconst c = <p>can't</p>;\nconst d = document.cookie;\n"
    assert scan_source(source) == [(2, "web-storage"), (4, "document-cookie")]


def test_an_unterminated_string_ends_at_its_line_and_a_template_may_span_lines() -> None:
    assert scan_source("const a = 'oops\nconst b = localStorage;\n") == [(2, "web-storage")]
    assert scan_source("const a = `one\ntwo ${localStorage.length}\nthree`;\n") == [(2, "web-storage")]
    assert scan_source("const a = `one\ntwo cookie\nthree`; document.cookie = 'x';\n") == [(3, "document-cookie")]


def test_a_regular_expression_is_read_as_text_and_so_a_name_in_one_is_refused_and_listed_if_it_is_meant() -> None:
    """The names are matched in the view that keeps strings and regular expressions: a division taken for a regular expression must not
    hide a use, so a regular expression that spells `document.cookie` is refused too (an allowed entry says why, if there ever is one)."""
    assert scan_source("const regex = /document.cookie/;") == [(1, "document-cookie")]


def test_a_division_is_not_a_regular_expression_and_a_regular_expression_hides_its_quotes() -> None:
    assert scan_source("const half = total / 2; const x = 'a'; localStorage.clear();") == [(1, "web-storage")]
    assert scan_source("const q = /\"|'|`/; localStorage.clear();") == [(1, "web-storage")]
    assert scan_source("return /[/'`]/.test(x) && localStorage.length;") == [(1, "web-storage")]


def test_the_scan_of_a_tree_reports_the_file_and_the_line_and_honours_the_allow_list(tmp_path: Path) -> None:
    web = tmp_path / "web"
    (web / "src" / "deep").mkdir(parents=True)
    (web / "src" / "a.ts").write_text("export const a = 1;\n", encoding="utf-8")
    (web / "src" / "deep" / "b.tsx").write_text("export const b = () => {\n  localStorage.setItem('k', 'v');\n};\n", encoding="utf-8")
    (web / "src" / "styles.css").write_text("/* localStorage */ body { color: red }\n", encoding="utf-8")
    (web / "index.html").write_text("<script>document.cookie = 'a=b'</script>\n", encoding="utf-8")
    hits, stale, files = scan_tree(web, {})
    assert (hits, stale, files) == ([Hit("index.html", 1, "document-cookie"), Hit("src/deep/b.tsx", 2, "web-storage")], [], 3)
    allowed = {("src/deep/b.tsx", "web-storage"): "a value of the page's layout, never of a learner", ("src/a.ts", "indexeddb"): "never used"}
    hits, stale, _files = scan_tree(web, allowed)
    assert hits == [Hit("index.html", 1, "document-cookie")]
    assert stale == [("src/a.ts", "indexeddb")], "an allowed entry that matches nothing is reported"


def test_an_allowed_use_is_for_one_rule_in_one_file_and_not_for_the_directory(tmp_path: Path) -> None:
    web = tmp_path / "web"
    (web / "src").mkdir(parents=True)
    (web / "src" / "a.ts").write_text("localStorage.clear(); document.cookie = '';\n", encoding="utf-8")
    (web / "src" / "b.ts").write_text("localStorage.clear();\n", encoding="utf-8")
    hits, _stale, _files = scan_tree(web, {("src/a.ts", "web-storage"): "the layout's density, which is not a learner's data at all"})
    assert hits == [Hit("src/a.ts", 1, "document-cookie"), Hit("src/b.ts", 1, "web-storage")]


def test_the_rules_have_distinct_codes_and_say_why() -> None:
    codes = [rule.code for rule in RULES]
    assert len(codes) == len(set(codes)) == 8
    assert all(len(rule.why.split()) >= 6 for rule in RULES)
