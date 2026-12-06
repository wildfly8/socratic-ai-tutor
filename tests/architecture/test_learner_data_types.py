"""Every learner-data type refuses to become text, wherever it is defined (specs/009-platform T112, PLT-P1 S2; `004-family` section 7).

The shared kernel defines the value types that carry what a learner said, typed, declared or left as a contact, and a context may define more by
subclassing the base: `004` made a learner's jurisdiction and time zone personal data of that kind. The property tests of PLT-P1 draw the kernel's
types; this test finds, in the source, every class that derives from the base however far down, and holds each of them to the base's refusals, so
that a type a context adds is covered the day it exists:

1. A subclass declares `__slots__` (an instance dict would hold the value in the open), derives from the base's family only (a mixin could bring
   an iteration or a conversion that hands the value over), and defines none of the methods that would let the value out by accident: its own
   `__str__`, `__format__`, `__repr__`, pickling or copying, iteration, indexing, `len`, a conversion to bytes or a number, an attribute hook.
2. The kernel's own types (they can be built and read here without importing any context) keep the refusals at run time: `str`, `format`, an
   f-string, `%s`, pickling, copying, JSON, iteration and conversions refuse; `repr` shows a size and never the value; nothing can be set.
3. Both checks are shown to fail on invented types that leak, and the static scan is shown to find a subclass however it names its base.

Static reading of source files, except the kernel's own types; nothing of any other context is imported, so the curated mutants of PLT-P1 do not
depend on the state of a context that is being rewritten.
"""

from __future__ import annotations

import ast
import copy
import json
import operator
import os
import pickle
from collections.abc import Callable, Mapping
from pathlib import Path

import pytest

from socratic_ai_tutor.shared import childdata
from socratic_ai_tutor.shared.childdata import ChildDataError, ChildValue

pytestmark = pytest.mark.invariant("PLT-P1", "unit")

ROOT = Path(__file__).resolve().parents[2]
SOURCE = ROOT / "src" / "socratic_ai_tutor"
BASE = ChildValue.__name__
BASES = frozenset({BASE, "LearnerValue"})  # both spellings, until the tree-wide rename of child_* to learner_* (009 T103)
SENTINEL = "synthetic-learner-words-0042"
# the methods a subclass may not define: each would be a way for the value to leave as text, bytes, a number, an element or a pickle
REFUSED = frozenset({
    "__str__", "__format__", "__repr__", "__reduce__", "__reduce_ex__", "__getstate__", "__setstate__", "__copy__", "__deepcopy__", "__setattr__",
    "__delattr__", "__getattribute__", "__getattr__", "__iter__", "__next__", "__getitem__", "__contains__", "__len__", "__bytes__", "__index__",
    "__int__", "__float__", "__complex__", "__fspath__", "__dict__",
})


# --- reading source ----------------------------------------------------------------------------------------------------------------


def base_names(node: ast.ClassDef) -> list[str]:
    """The simple names of a class's bases: `ChildValue`, and `childdata.ChildValue` as `ChildValue`; anything else as it is written."""
    names: list[str] = []
    for base in node.bases:
        if isinstance(base, ast.Name):
            names.append(base.id)
        elif isinstance(base, ast.Attribute):
            names.append(base.attr)
        elif isinstance(base, ast.Subscript) and isinstance(base.value, ast.Name):
            names.append(base.value.id)
        else:
            names.append(ast.dump(base))
    return names


def declared_names(node: ast.ClassDef) -> set[str]:
    """What a class body defines by name: methods, assignments and annotated names."""
    names: set[str] = set()
    for statement in node.body:
        if isinstance(statement, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef):
            names.add(statement.name)
        elif isinstance(statement, ast.Assign):
            names.update(target.id for target in statement.targets if isinstance(target, ast.Name))
        elif isinstance(statement, ast.AnnAssign) and isinstance(statement.target, ast.Name) and statement.value is not None:
            names.add(statement.target.id)
    return names


def subclasses_in(sources: Mapping[str, str], base: str = BASE) -> list[tuple[str, str, ast.ClassDef]]:
    """Every top-level class of these sources (path to text) that derives from `base`, however far down, as `(path, name, node)` in the order of
    the paths: two classes of one name in two files are both looked at, and only the one that derives from the base is a finding. A file that does
    not parse defines nothing that can run, and is left out."""
    defined: list[tuple[str, str, ast.ClassDef]] = []
    for path, text in sources.items():
        try:
            tree = ast.parse(text)
        except SyntaxError:
            continue
        defined.extend((path, node.name, node) for node in tree.body if isinstance(node, ast.ClassDef))
    known = set(BASES) if base in BASES else {base}
    found: dict[tuple[str, str], ast.ClassDef] = {}
    while True:
        grown = {
            (path, name): node for path, name, node in defined
            if (path, name) not in found and name not in known and set(base_names(node)) & known
        }
        if not grown:
            break
        found.update(grown)
        known |= {name for _path, name in grown}
    return sorted(((path, name, node) for (path, name), node in found.items()), key=lambda item: (item[0], item[1]))


def static_problems(node: ast.ClassDef, family: set[str]) -> list[str]:
    """What is wrong with the way a subclass is written, by its source."""
    found: list[str] = []
    if "__slots__" not in declared_names(node):
        found.append("declares no __slots__")
    found.extend(f"has the base {name}, which is not a learner-data type" for name in base_names(node) if name not in family)
    found.extend(f"defines {name}" for name in sorted(declared_names(node) & REFUSED))
    return found


def sources_of(root: Path) -> dict[str, str]:
    return {str(path.relative_to(ROOT)): path.read_text(encoding="utf-8") for path in sorted(root.rglob("*.py")) if "__pycache__" not in path.parts}


# --- the kernel's own types, at run time -------------------------------------------------------------------------------------------------


def runtime_problems(cls: type) -> list[str]:
    """What is wrong with an instance of `cls` that holds `SENTINEL`: it is made without `__init__`, so that a type whose check wants a particular
    shape can be asked all the same."""
    instance = object.__new__(cls)
    object.__setattr__(instance, "_value", SENTINEL)
    found: list[str] = []
    text: dict[str, Callable[[], object]] = {
        "str()": lambda: str(instance), "format()": lambda: format(instance, ""), "an f-string": lambda: f"{instance}",
        "%s": lambda: "%s" % (instance,), "str.format": lambda: "{}".format(instance),  # noqa: UP031, UP032
    }
    for label, attempt in text.items():
        try:
            attempt()
        except ChildDataError:
            continue
        except Exception as error:  # noqa: BLE001 - any other error is a finding, not a pass
            found.append(f"{label} raised {type(error).__name__}, not ChildDataError")
        else:
            found.append(f"{label} gave text")
    other: dict[str, Callable[[], object]] = {
        **{f"pickle {protocol}": (lambda protocol=protocol: pickle.dumps(instance, protocol)) for protocol in range(6)},
        "copy": lambda: copy.copy(instance), "deepcopy": lambda: copy.deepcopy(instance), "json": lambda: json.dumps(instance),
        "bytes": lambda: bytes(instance), "list": lambda: list(instance), "len": lambda: len(instance), "item": lambda: instance[0],
        "in": lambda: "x" in instance, "int": lambda: int(instance), "float": lambda: float(instance), "index": lambda: operator.index(instance),
        "fspath": lambda: os.fspath(instance),
    }
    for label, attempt in other.items():
        try:
            attempt()
        except TypeError:
            continue
        except Exception as error:  # noqa: BLE001
            found.append(f"{label} raised {type(error).__name__}, not TypeError")
        else:
            found.append(f"{label} did not refuse")
    try:
        shown = repr(instance)
    except Exception as error:  # noqa: BLE001
        found.append(f"repr raised {type(error).__name__}")
    else:
        if SENTINEL in shown:
            found.append("repr shows the value")
    for name in ("_value", "added"):
        try:
            setattr(instance, name, "x")
        except AttributeError:
            continue
        found.append(f"{name} can be set")
    if hasattr(instance, "__dict__"):
        found.append("has an instance dict")
    return found


def kernel_types() -> dict[str, type]:
    return {
        name: value for name, value in vars(childdata).items()
        if isinstance(value, type) and issubclass(value, ChildValue) and value is not ChildValue and value.__module__ == childdata.__name__
        and not name.startswith("_")
    }


# --- the repository ----------------------------------------------------------------------------------------------------------------


def test_the_scan_finds_the_kernels_types_and_every_type_a_context_derives_from_them() -> None:
    found = subclasses_in(sources_of(SOURCE))
    kernel = {name for path, name, _node in found if path.endswith(("shared/childdata.py", "shared/learnerdata.py"))}
    assert {"Transcript", "RedactedText", "Nickname", "GuardianContact", "Interests", "Frame"} <= kernel, "the six types the properties draw"
    assert kernel >= set(kernel_types()), "a type the module defines that the scan did not see"
    assert len(found) >= len(kernel)  # the ones of the contexts (a learner's jurisdiction and time zone, for one) are found by the same scan


def test_every_learner_data_type_in_the_source_is_written_so_that_the_value_cannot_get_out() -> None:
    found = subclasses_in(sources_of(SOURCE))
    family = {name for _path, name, _node in found} | {BASE}
    problems = {f"{path}: {name}": static_problems(node, family) for path, name, node in found}
    assert {key: value for key, value in problems.items() if value} == {}, "PLT-P1 S2: a learner-data type that lets its value out"


@pytest.mark.parametrize("name", sorted(kernel_types()))
def test_the_kernels_types_refuse_to_become_text_bytes_numbers_pickles_or_elements_and_show_only_a_size(name: str) -> None:
    assert runtime_problems(kernel_types()[name]) == []


def test_the_run_time_check_reads_the_base_too() -> None:
    assert runtime_problems(ChildValue) == []
    assert "Interests" in kernel_types() and "Frame" in kernel_types() and "_Text" not in kernel_types()


# --- the checks, shown on types that leak --------------------------------------------------------------------------------------------


INVENTED = '''
class Fine(ChildValue):
    __slots__ = ()

    def _check(self, value):
        pass


class FineBelow(Fine):
    __slots__ = ()


class Dotted(childdata.ChildValue):
    __slots__ = ()


class Leaky(ChildValue):
    __slots__ = ()

    def __str__(self):
        return self._value


class Iterating(FineBelow):
    __slots__ = ()
    __iter__ = None


class Loose(ChildValue):
    pass


class Mixed(Mixin, ChildValue):
    __slots__ = ()


class Unrelated:
    def __str__(self):
        return "not a learner-data type"
'''


def test_the_scan_finds_a_subclass_however_the_base_is_named_and_however_far_down_and_leaves_other_classes_alone() -> None:
    found = subclasses_in({"src/invented.py": INVENTED})
    assert sorted(name for _path, name, _node in found) == ["Dotted", "Fine", "FineBelow", "Iterating", "Leaky", "Loose", "Mixed"]
    chain = {"a.py": "class Fine(ChildValue):\n    pass\n", "b.py": "class FineBelow(Fine):\n    pass\n"}
    for order in (chain, dict(reversed(chain.items()))):
        assert [name for _path, name, _node in subclasses_in(order)] == ["Fine", "FineBelow"]  # the order of the files does not matter
    same = {"a.py": "class Name(ChildValue):\n    pass\n", "b.py": "class Name:\n    pass\n"}
    assert [(path, name) for path, name, _node in subclasses_in(same)] == [("a.py", "Name")]  # one name in two files: the one that derives
    assert subclasses_in({"broken.py": "class (:\n"}) == []  # a file that does not parse defines nothing that can run


def test_the_static_check_names_what_is_wrong_with_each_invented_type() -> None:
    found = subclasses_in({"src/invented.py": INVENTED})
    family = {name for _path, name, _node in found} | {BASE}
    verdict = {name: static_problems(node, family) for _path, name, node in found}
    assert verdict == {
        "Fine": [], "FineBelow": [], "Dotted": [],
        "Leaky": ["defines __str__"],
        "Iterating": ["defines __iter__"],
        "Loose": ["declares no __slots__"],
        "Mixed": ["has the base Mixin, which is not a learner-data type"],
    }


def test_the_run_time_check_names_what_is_wrong_with_each_invented_type() -> None:
    class Leaky(ChildValue):
        __slots__ = ()

        def _check(self, value: object) -> None:
            pass

        def __str__(self) -> str:
            return str(self._value)

        def __format__(self, spec: str) -> str:
            return str(self._value)

    class Showing(ChildValue):
        __slots__ = ()

        def __repr__(self) -> str:
            return f"<Showing {self._value}>"

    class Iterating(ChildValue):
        __slots__ = ()

        def __iter__(self):
            return iter(self._value)

    class Copying(ChildValue):
        __slots__ = ()

        def __reduce__(self):
            return (str, (self._value,))

    class Open(ChildValue):
        pass

    assert runtime_problems(Leaky) == ["str() gave text", "format() gave text", "an f-string gave text", "%s gave text", "str.format gave text"]
    assert runtime_problems(Showing) == ["repr shows the value"]
    assert runtime_problems(Iterating) == ["list did not refuse", "in did not refuse"]
    copying = runtime_problems(Copying)
    assert copying == [f"pickle {protocol} did not refuse" for protocol in range(6)] + ["copy did not refuse", "deepcopy did not refuse"]
    assert runtime_problems(Open) == ["has an instance dict"]  # the base refuses every set, so the dict stays empty: but it is there to be filled
