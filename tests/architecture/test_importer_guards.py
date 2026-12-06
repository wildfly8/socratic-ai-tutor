"""The guards around the knowledge-base importer (specs/009-platform T109, FR-PLT-21, PLT-D35, SC-PLT-11).

The owner's essays are exported into `content/kb/`; `003`'s importer command reads them and nothing else does. The rules, each shown to fail
on an invented example before it is trusted on the repository:

1. Only the command names `content/kb/`: no module of `src/`, `tools/` or the tests of the other contexts writes the path (the command's own
   two defaults are the allowance), and no workflow, configuration or web file mentions it outside a comment. A docstring and a comment may.
2. The command is never part of a process: nothing in `src/` or `tools/` imports the command or the reader of the directory, the platform and
   the composition root import none of the importer's modules, and no job or process of the composition table is an importer.
3. The command opens no network connection and holds no secret, and sees no learner's data: the modules it imports (all of them, through
   every package that is loaded on the way) import no network or process library, read no environment variable, name no credential and belong
   to `curriculum` and the shared kernel only. Its one model call, the drafting route, comes in through a port that the composition root
   supplies, and only if the owner allows it (PLT-Q18).
4. No image's build context holds `content/`: every `.dockerignore` that can be a build context excludes it, a `Dockerfile` copies none of
   it, and where an image is built with no `.dockerignore` the build context is refused. **No image exists yet (T002, T040), so on the
   repository this rule finds nothing to check until one does**; the checker itself is shown on invented build contexts below.

Static reading of source files only: it runs nothing and opens none of the essays. Names of the importer's modules are `003`'s (its plan);
if `003` renames one, the constants below are the one place to follow.
"""

from __future__ import annotations

import ast
import re
from collections.abc import Iterable
from functools import cache
from pathlib import Path

import pytest

pytestmark = pytest.mark.invariant("PLT-P1", "unit")

ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / "src"
PACKAGE = "socratic_ai_tutor"
THIS_FILE = Path(__file__).resolve()

CONTENT = "content"
ROOTED = (CONTENT + "/kb", CONTENT + "/inquiries")  # written in two parts: this file does not contain what it looks for
COMMAND = f"{PACKAGE}.curriculum.adapters.cli"
READER = f"{PACKAGE}.curriculum.adapters.kb_directory"
IMPORTER_MODULES = (
    COMMAND, READER, f"{PACKAGE}.curriculum.adapters.content_files", f"{PACKAGE}.curriculum.adapters.import_log",
    f"{PACKAGE}.curriculum.application.importer",
)
# what the command itself may write: the default places of the owner's content, the only place the product knows where it is kept
ALLOWED_PATHS = {
    ("src/socratic_ai_tutor/curriculum/adapters/cli.py", CONTENT + "/kb"),
    ("src/socratic_ai_tutor/curriculum/adapters/cli.py", CONTENT + "/inquiries/drafts"),
}
PATH_CALLS = frozenset({"Path", "PurePath", "PurePosixPath", "PureWindowsPath", "join", "joinpath", "open"})

NETWORK_AND_PROCESS = frozenset({
    "socket", "ssl", "http", "urllib", "urllib3", "ftplib", "smtplib", "imaplib", "poplib", "nntplib", "telnetlib", "xmlrpc", "socketserver",
    "wsgiref", "asyncio", "selectors", "select", "webbrowser", "subprocess", "asyncpg", "psycopg", "psycopg_pool", "httpx", "requests", "aiohttp",
    "websockets", "anthropic", "openai", "fastapi", "starlette", "uvicorn", "grpc", "boto3", "botocore", "langgraph", "langchain",
    "langchain_core", "opentelemetry",
})
SECRET_LIBRARIES = frozenset({"getpass", "keyring", "dotenv"})
ENVIRONMENT = frozenset({"environ", "environb", "getenv", "getenvb"})
CREDENTIAL_NAME = re.compile(r"[A-Z][A-Z0-9_]{3,}")
CREDENTIAL_WORD = re.compile(r"KEY|SECRET|TOKEN|PASSWORD|PASSWD|CREDENTIAL|DSN|DATABASE_URL|AUTH")
LEARNER_DATA_MODULES = (f"{PACKAGE}.shared.childdata", f"{PACKAGE}.shared.learnerdata")


# --- reading source -----------------------------------------------------------------------------------------------------------------


def docstring_nodes(tree: ast.AST) -> set[int]:
    found: set[int] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Module | ast.ClassDef | ast.FunctionDef | ast.AsyncFunctionDef):
            body = node.body
            if body and isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant) and isinstance(body[0].value.value, str):
                found.add(id(body[0].value))
    return found


def call_name(func: ast.expr) -> str:
    return func.attr if isinstance(func, ast.Attribute) else func.id if isinstance(func, ast.Name) else ""


def names_the_content_directory(source: str) -> list[str]:
    """The paths into `content/` that a Python source writes outside its docstrings and comments: a string that is, or contains after a
    separator or a space, a path rooted at the essays' directory or the drafts', and the bare name `content` given to `Path(...)`,
    `os.path.join` or the `/` operator, which is how a path is built in parts."""
    tree = ast.parse(source)
    docstrings = docstring_nodes(tree)
    found: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in docstrings:
            text = node.value.replace("\\", "/")
            if any(text.startswith(rooted) or f"/{rooted}" in text or f" {rooted}" in text for rooted in ROOTED):
                found.append(node.value)
        if isinstance(node, ast.Call) and call_name(node.func) in PATH_CALLS:
            found += [arg.value for arg in node.args if isinstance(arg, ast.Constant) and arg.value == CONTENT]
        if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Div):
            found += [side.value for side in (node.left, node.right) if isinstance(side, ast.Constant) and side.value == CONTENT]
    return found


def names_the_content_directory_in_text(text: str) -> list[str]:
    """The lines of a configuration, workflow or web file that name the essays' directory and are not a comment."""
    found = []
    for line in text.splitlines():
        stripped = line.strip()
        if stripped.startswith(("#", "//", "/*", "*")):
            continue
        if any(rooted in re.sub(r"\\+", "/", line) for rooted in ROOTED):  # a backslash, or the escaped pair of one, is a separator
            found.append(stripped)
    return found


def module_name(path: Path, root: Path = SRC) -> str:
    parts = list(path.relative_to(root).with_suffix("").parts)
    return ".".join(parts[:-1] if parts[-1] == "__init__" else parts)


def module_file(name: str, root: Path = SRC) -> Path | None:
    base = root.joinpath(*name.split("."))
    if base.with_suffix(".py").is_file():
        return base.with_suffix(".py")
    return base / "__init__.py" if (base / "__init__.py").is_file() else None


def imported_names(source: str, package: str) -> list[str]:
    """Every module a source imports, by dotted name: `import a.b`, `from a import b` (which may be a module, so `a.b` too) and the relative forms
    resolved against `package` (the package the source lives in)."""
    found: list[str] = []
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            found += [alias.name for alias in node.names]
        elif isinstance(node, ast.ImportFrom):
            if node.level:
                base = package.split(".") if package else []
                base = base[: len(base) - (node.level - 1)] if node.level > 1 else base
                target = ".".join([*base, *([node.module] if node.module else [])])
            else:
                target = node.module or ""
            found.append(target)
            found += [f"{target}.{alias.name}" for alias in node.names if alias.name != "*"]
    return found


def closure(entry: str, root: Path = SRC, package: str = PACKAGE) -> tuple[dict[str, Path], dict[str, set[str]]]:
    """The modules of `package` that loading `entry` loads (what it imports, what those import, and the `__init__` of every package on the way),
    and the modules outside `package` that any of them imports, each with the modules that import it."""
    seen: dict[str, Path] = {}
    outside: dict[str, set[str]] = {}
    pending = [entry]
    while pending:
        name = pending.pop()
        path = module_file(name, root)
        if name in seen or path is None or not name.startswith(package):
            continue
        seen[name] = path
        parts = name.split(".")
        pending += [".".join(parts[:i]) for i in range(1, len(parts))]
        home = name if path.name == "__init__.py" else ".".join(parts[:-1])
        for target in imported_names(path.read_text(encoding="utf-8"), home):
            if target.startswith(package):
                pending.append(target)
            elif target:
                outside.setdefault(target, set()).add(name)
    return seen, outside


def uses_the_environment(source: str) -> list[str]:
    """Reads of the process environment: `os.environ`, `os.getenv`, and the same names imported from `os`."""
    tree = ast.parse(source)
    found = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Attribute) and node.attr in ENVIRONMENT and isinstance(node.value, ast.Name) and node.value.id == "os":
            found.append(f"os.{node.attr}")
        if isinstance(node, ast.ImportFrom) and node.module == "os":
            found += [f"os.{alias.name}" for alias in node.names if alias.name in ENVIRONMENT]
    return found


def names_a_credential(source: str) -> list[str]:
    """String constants outside docstrings that look like the name of an environment variable or a setting that holds a credential."""
    tree = ast.parse(source)
    docstrings = docstring_nodes(tree)
    return [
        node.value for node in ast.walk(tree)
        if isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in docstrings
        and CREDENTIAL_NAME.fullmatch(node.value) and CREDENTIAL_WORD.search(node.value)
    ]


@cache
def python_files(*parts: str) -> tuple[Path, ...]:
    base = ROOT.joinpath(*parts)
    return tuple(sorted(path for path in base.rglob("*.py") if "__pycache__" not in path.parts and ".venv" not in path.parts))


@cache
def source_of(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def relative(path: Path) -> str:
    return path.relative_to(ROOT).as_posix()


def tree_of(base: Path) -> list[Path]:
    """Every file under `base`, or none when there is no such directory."""
    return sorted(path for path in base.rglob("*") if path.is_file()) if base.is_dir() else []


# --- 1. only the command names the directory -------------------------------------------------------------------------------------------


@pytest.mark.parametrize("source", [
    'open("content/kb/essay.md")',
    'Path("content/inquiries/drafts")',
    'path = Path("content") / "kb"',
    'Path("a") / "content"',
    'os.path.join("content", "kb")',
    'root = r"/repo/content/kb"',
    'KB = "content\\\\kb"',
    'run("cp content/kb /tmp/x")',
])
def test_the_detector_finds_a_path_into_the_content_directory(source: str) -> None:
    assert names_the_content_directory(source), source


@pytest.mark.parametrize("source", [
    '"""Reads content/kb/ when asked."""\nx = 1',
    'def f():\n    """The export in content/kb/ is the owner\'s."""\n    return 1',
    "# content/kb/ is read by the command line\nx = 1",
    'name = "content"\ncontent_hash = "abc"',
    'text = "the content of the essay"',
    'Path(tmp_path) / "kb"',
    'message = {"role": "user", "content": text}',
])
def test_the_detector_leaves_a_docstring_a_comment_and_the_word_content_alone(source: str) -> None:
    assert names_the_content_directory(source) == [], source


@pytest.mark.parametrize("text", [
    "      - run: cp -r content/kb /tmp/export\n",
    "COPY content/kb /app/kb\n",
    '  const path = "content\\\\kb";\n',
    "paths = ['content/inquiries/drafts']\n",
])
def test_the_text_detector_finds_a_mention_in_a_workflow_a_dockerfile_or_a_web_file(text: str) -> None:
    assert names_the_content_directory_in_text(text), text


@pytest.mark.parametrize("text", ["# content/kb/ is never copied\n", "// content/kb stays out of the bundle\n", " * the content/kb export\n", "name: gate\n"])
def test_the_text_detector_leaves_a_comment_alone(text: str) -> None:
    assert names_the_content_directory_in_text(text) == [], text


def test_there_is_code_to_scan() -> None:
    names = {path.name for path in python_files("src")}
    assert {"cli.py", "kb_directory.py", "telemetry.py", "table.py"} <= names
    assert len(python_files("src")) > 200 and len(python_files("tests")) > 200
    # the working copy of a mutant run holds `src` and `tests` only: the tools are read where they are
    assert not (ROOT / "tools").is_dir() or len(python_files("tools")) >= 3


def test_only_the_command_writes_a_path_into_the_content_directory() -> None:
    """Source, tools, and the tests of every context but `003` (whose own test, `tests/unit/curriculum/test_architecture.py`, reads its tests)."""
    files = [*python_files("src"), *python_files("tools"), *python_files("tests")]
    violations = []
    for path in files:
        name = relative(path)
        if path == THIS_FILE or name.startswith(("tests/unit/curriculum/", "tests/property/curriculum/", "tests/integration/curriculum/",
                                                 "tests/contract/curriculum/", "tests/fixtures/curriculum/")):
            continue
        for value in names_the_content_directory(source_of(path)):
            if (name, value) not in ALLOWED_PATHS:
                violations.append(f"{name}: {value!r}")
    assert violations == [], "only the importer command names the owner's content; a test builds its own export in `tmp_path`"


def test_no_workflow_configuration_or_web_file_names_the_content_directory() -> None:
    files = [
        *tree_of(ROOT / ".github"),
        *(path for path in ROOT.iterdir() if path.is_file()),
        *tree_of(ROOT / "web" / "src"),
        *tree_of(ROOT / "web" / "public"),
    ]
    mentions = []
    for path in files:
        if not path.is_file() or path.suffix in {".png", ".jpg", ".ico", ".woff", ".woff2", ".lock", ".coverage"} or path.name in {".coverage", "uv.lock"}:
            continue
        try:
            text = path.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            continue
        mentions += [f"{relative(path)}: {line}" for line in names_the_content_directory_in_text(text)]
    assert mentions == []


# --- 2. the command is never part of a process -----------------------------------------------------------------------------------------


def targets(path: Path) -> list[str]:
    try:
        name = module_name(path)
    except ValueError:  # a script of `tools/`: no package, so a relative import has nothing to resolve against
        return imported_names(source_of(path), "")
    return imported_names(source_of(path), name if path.name == "__init__.py" else ".".join(name.split(".")[:-1]))


def under(name: str, modules: Iterable[str]) -> bool:
    return any(name == module or name.startswith(module + ".") for module in modules)


def test_the_import_reader_resolves_absolute_and_relative_forms() -> None:
    source = "import os.path\nfrom a.b import c\nfrom . import d\nfrom .e import f\nfrom ..g import h\nfrom .. import i\n"
    assert imported_names(source, "pkg.sub") == [
        "os.path", "a.b", "a.b.c", "pkg.sub", "pkg.sub.d", "pkg.sub.e", "pkg.sub.e.f", "pkg.g", "pkg.g.h", "pkg", "pkg.i",
    ]


def test_nothing_in_source_or_tools_imports_the_command_or_the_reader_of_the_directory() -> None:
    importers = []
    for path in [*python_files("src"), *python_files("tools")]:
        if relative(path) == "src/socratic_ai_tutor/curriculum/adapters/cli.py":
            continue  # the command imports the reader: that is what it is for
        importers += [f"{relative(path)} imports {name}" for name in targets(path) if under(name, (COMMAND, READER))]
    assert importers == []


def test_the_platform_and_the_composition_root_import_none_of_the_importers_modules() -> None:
    importers = []
    for base in ("platform", "composition"):
        for path in python_files("src", "socratic_ai_tutor", base):
            importers += [f"{relative(path)} imports {name}" for name in targets(path) if under(name, IMPORTER_MODULES)]
    assert importers == []


def test_no_job_or_process_of_the_composition_table_is_an_importer() -> None:
    from socratic_ai_tutor.composition.table import JOBS, PROCESSES

    words = re.compile(r"import|\bkb\b|essay|draft")
    assert not [job.name for job in JOBS if words.search(job.name.partition(".")[2])]
    # the one job of the curriculum context is the nightly audit of the retrieval log (003 T091), which reads the log and none of the owner's files
    assert {job.name for job in JOBS if job.context == "curriculum"} <= {"curriculum.retrieval_audit"}
    assert not [process.name for process in PROCESSES if words.search(process.name) or any(words.search(server) for server in process.servers)]


# --- 3. the command opens no connection, holds no secret and sees no learner's data -------------------------------------------------------


@pytest.fixture(scope="module")
def importer_closure() -> tuple[dict[str, Path], dict[str, set[str]]]:
    return closure(COMMAND)


def test_the_closure_reader_follows_imports_and_the_packages_on_the_way(tmp_path: Path) -> None:
    for name, text in {
        "pkg/__init__.py": "from . import boot\n",
        "pkg/boot.py": "import json\n",
        "pkg/a/__init__.py": "",
        "pkg/a/entry.py": "from ..lib import helper\nimport socket\n",
        "pkg/lib.py": "helper = 1\nimport requests.adapters\n",
        "pkg/unused.py": "import ftplib\n",
    }.items():
        (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / name).write_text(text, encoding="utf-8")
    seen, outside = closure("pkg.a.entry", tmp_path, "pkg")
    assert set(seen) == {"pkg", "pkg.boot", "pkg.a", "pkg.a.entry", "pkg.lib"}
    assert set(outside) == {"json", "socket", "requests.adapters"} and "ftplib" not in outside


def test_the_closure_of_the_command_is_found_and_has_the_modules_the_command_needs(importer_closure) -> None:
    seen, outside = importer_closure
    assert COMMAND in seen and READER in seen and f"{PACKAGE}.curriculum" in seen and f"{PACKAGE}.shared.clock" in seen
    assert len(seen) >= 15 and {"argparse", "pathlib"} <= set(outside)  # not vacuous: it reads the command and what it loads


def test_the_command_imports_no_network_or_process_library(importer_closure) -> None:
    _, outside = importer_closure
    assert {name: sorted(who) for name, who in outside.items() if name.split(".")[0] in NETWORK_AND_PROCESS} == {}


def test_the_command_holds_no_secret(importer_closure) -> None:
    seen, outside = importer_closure
    assert {name for name in outside if name.split(".")[0] in SECRET_LIBRARIES} == set()
    environment = {name: uses_the_environment(source_of(path)) for name, path in seen.items() if uses_the_environment(source_of(path))}
    credentials = {name: names_a_credential(source_of(path)) for name, path in seen.items() if names_a_credential(source_of(path))}
    assert environment == {} and credentials == {}


def test_the_command_sees_no_learners_data(importer_closure) -> None:
    seen, _ = importer_closure
    contexts = {name.split(".")[1] for name in seen if name.count(".") >= 1}
    assert contexts - {"curriculum", "shared"} == set(), contexts - {"curriculum", "shared"}
    assert [name for name in seen if under(name, LEARNER_DATA_MODULES)] == []


@pytest.mark.parametrize(("source", "found"), [
    ("import os\nkey = os.environ['X']\n", ["os.environ"]),
    ("import os\nkey = os.getenv('X')\n", ["os.getenv"]),
    ("from os import environ\n", ["os.environ"]),
    ("from os import path, getenv\n", ["os.getenv"]),
    ("import os\nos.replace('a', 'b')\n", []),
    ("environ = {}\nenviron['a'] = 1\n", []),
])
def test_the_environment_detector(source: str, found: list[str]) -> None:
    assert uses_the_environment(source) == found


@pytest.mark.parametrize(("source", "found"), [
    ('KEY = "ANTHROPIC_API_KEY"\n', ["ANTHROPIC_API_KEY"]),
    ('ENV = "SOCRATIC_AI_TUTOR_DATABASE_URL"\n', ["SOCRATIC_AI_TUTOR_DATABASE_URL"]),
    ('headers = {"Authorization": "TOKEN_X1"}\n', ["TOKEN_X1"]),
    ('"""Reads ANTHROPIC_API_KEY."""\nx = "the key of the door"\n', []),
    ('LABEL = "KEEP_ALL"\n', []),
])
def test_the_credential_detector(source: str, found: list[str]) -> None:
    assert names_a_credential(source) == found


# --- 4. no image's build context holds the content directory ---------------------------------------------------------------------------


def dockerignore_excludes_content(text: str) -> bool:
    """Whether a `.dockerignore` leaves `content/` out of the context: a pattern that names it or its `kb` directory (or any depth of either),
    and no later `!` line that puts it back. Later lines win, as Docker reads them."""
    excluded = False
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        negated = line.startswith("!")
        pattern = line.lstrip("!").strip().lstrip("/").removeprefix("./").removeprefix("**/").rstrip("/").removesuffix("/**").rstrip("/")
        if pattern in {CONTENT, ROOTED[0], "*"} or re.fullmatch(r"content/\*{1,2}", line.lstrip("!/")) or pattern == "content/*":
            excluded = not negated
        elif negated and (pattern.startswith(CONTENT + "/") or pattern == CONTENT):
            excluded = False
    return excluded


def dockerfile_copies_content(text: str) -> list[str]:
    found = []
    for raw in text.splitlines():
        words = raw.strip().split()
        if len(words) >= 3 and words[0].upper() in {"COPY", "ADD"}:
            sources = [word for word in words[1:-1] if not word.startswith("--")]
            found += [word for word in sources if word.strip("./") == CONTENT or word.lstrip("./").startswith(CONTENT + "/")]
    return found


def build_context_problems(root: Path) -> list[str]:
    """What is wrong with the images that `root` builds, if any: an image file (`Dockerfile*`, `*.Dockerfile`, `compose*.y*ml`) with no
    `.dockerignore` that leaves `content/` out beside it or at the root, a `.dockerignore` that does not, or a `COPY` of `content/`."""
    skipped = {".git", ".venv", "node_modules", "__pycache__", ".mypy_cache", ".ruff_cache", ".hypothesis", "mutants"}
    files = [path for path in root.rglob("*") if path.is_file() and not skipped & set(path.relative_to(root).parts)]
    dockerfiles = [p for p in files if p.name.startswith("Dockerfile") or p.suffix == ".Dockerfile"]
    composes = [p for p in files if re.fullmatch(r"(docker-)?compose.*\.ya?ml", p.name)]
    problems = []
    for path in dockerfiles:
        problems += [f"{path.relative_to(root).as_posix()} copies {copied}" for copied in dockerfile_copies_content(path.read_text(encoding="utf-8"))]
    if not (dockerfiles or composes):
        return problems
    ignores = [p for p in files if p.name == ".dockerignore"]
    if not ignores:
        problems.append("an image is built and no .dockerignore leaves content/ out of its context")
    problems += [f"{p.relative_to(root).as_posix()} does not leave content/ out" for p in ignores if not dockerignore_excludes_content(p.read_text(encoding="utf-8"))]
    return problems


def write(root: Path, files: dict[str, str]) -> Path:
    for name, text in files.items():
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_text(text, encoding="utf-8")
    return root


@pytest.mark.parametrize("text", ["content\n", "content/\n", "/content\n", "content/**\n", "**/content\n", "content/kb\n", "# no\n.git\ncontent\n", "content/*\n"])
def test_a_dockerignore_that_leaves_the_content_directory_out_is_read_as_one(text: str) -> None:
    assert dockerignore_excludes_content(text), text


@pytest.mark.parametrize("text", ["", ".git\nnode_modules\n", "# content\n", "content\n!content/kb\n", "contents\n", "src/content\n", "web/content\n"])
def test_a_dockerignore_that_does_not_is_read_as_one_that_does_not(text: str) -> None:
    assert not dockerignore_excludes_content(text), text


def test_the_build_context_checker_finds_each_way_to_put_the_content_directory_in_an_image(tmp_path: Path) -> None:
    assert build_context_problems(write(tmp_path / "none", {"README.md": "no image\n"})) == []
    assert build_context_problems(write(tmp_path / "good", {"Dockerfile": "COPY . /app\n", ".dockerignore": ".git\ncontent\n"})) == []
    assert build_context_problems(write(tmp_path / "compose", {"infra/compose.dev.yml": "services: {}\n", ".dockerignore": "content/\n"})) == []
    missing = build_context_problems(write(tmp_path / "missing", {"Dockerfile": "COPY . /app\n"}))
    assert missing == ["an image is built and no .dockerignore leaves content/ out of its context"]
    weak = build_context_problems(write(tmp_path / "weak", {"Dockerfile": "COPY . /app\n", ".dockerignore": ".git\n"}))
    assert weak == [".dockerignore does not leave content/ out"]
    back = build_context_problems(write(tmp_path / "back", {"Dockerfile": "COPY . /app\n", ".dockerignore": "content\n!content/kb\n"}))
    assert back == [".dockerignore does not leave content/ out"]
    copied = build_context_problems(write(tmp_path / "copied", {"Dockerfile": "COPY content/kb /app/kb\n", ".dockerignore": "content\n"}))
    assert copied == ["Dockerfile copies content/kb"]
    nested = build_context_problems(write(tmp_path / "nested", {"infra/api.Dockerfile": "ADD ./content /c\n", ".dockerignore": "content\n"}))
    assert nested == ["infra/api.Dockerfile copies ./content"]


def test_no_image_of_the_repository_has_the_content_directory_in_its_build_context() -> None:
    """Nothing to check while no image is built (T002, T040): the rule starts to bite with the first `Dockerfile` or compose file."""
    assert build_context_problems(ROOT) == []


def test_the_files_that_would_make_an_image_are_found_where_they_would_be(tmp_path: Path) -> None:
    write(tmp_path, {"infra/Dockerfile.api": "COPY content /c\n", "deep/er/Dockerfile": "COPY . .\n", ".dockerignore": "content\n"})
    assert build_context_problems(tmp_path) == ["infra/Dockerfile.api copies content"]
