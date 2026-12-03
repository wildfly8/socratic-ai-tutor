"""Which harness the golden evidence plays (tests/golden/harness_under_test.py; T044): the one `SOCRATIC_AI_TUTOR_GOLDEN_HARNESS` names, built with the
options it can take, or else the reference harness."""

from __future__ import annotations

import sys
import types
from collections.abc import Iterator

import pytest

from socratic_ai_tutor.evaluation.contracts import HarnessOptions
from tests.golden.harness_under_test import (
    HARNESS_VARIABLE,
    build,
    harness_under_test,
    reference_harness,
    takes_options,
    wired_harness,
    wired_target,
)
from tests.golden.reference_tutor import ReferenceHarness, make_reference_harness

MODULE = "socratic_ai_tutor_test_golden_adapter"


class Marker:
    """A harness object the tests recognise: it has `open`, which is what makes it a harness."""

    async def open(self, spec):  # type: ignore[no-untyped-def]
        raise NotImplementedError


@pytest.fixture
def adapter_module() -> Iterator[types.ModuleType]:
    module = types.ModuleType(MODULE)
    sys.modules[MODULE] = module
    yield module
    del sys.modules[MODULE]


def test_with_nothing_named_there_is_no_wired_harness_and_the_reference_is_the_subject(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv(HARNESS_VARIABLE, raising=False)
    assert wired_target() is None and wired_harness() is None
    subject = harness_under_test(HarnessOptions(shuffle=9))
    assert isinstance(subject, ReferenceHarness) and subject.shuffle == 9
    monkeypatch.setenv(HARNESS_VARIABLE, "")
    assert wired_target() is None  # an empty variable names nothing


def test_the_reference_factory_gives_the_options_to_the_reference(monkeypatch: pytest.MonkeyPatch) -> None:
    harness = reference_harness(HarnessOptions(shuffle=4))
    assert isinstance(harness, ReferenceHarness) and harness.shuffle == 4
    assert make_reference_harness(HarnessOptions()).shuffle is None


def test_a_named_factory_is_built_with_the_options(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(HARNESS_VARIABLE, "tests.golden.reference_tutor:make_reference_harness")
    assert wired_target() == "tests.golden.reference_tutor:make_reference_harness"
    harness = harness_under_test(HarnessOptions(shuffle=21))
    assert isinstance(harness, ReferenceHarness) and harness.shuffle == 21


def test_a_named_function_of_no_argument_is_called(monkeypatch: pytest.MonkeyPatch, adapter_module: types.ModuleType) -> None:
    sentinel = Marker()
    adapter_module.make = lambda: sentinel  # type: ignore[attr-defined]
    monkeypatch.setenv(HARNESS_VARIABLE, f"{MODULE}:make")
    assert harness_under_test(HarnessOptions(shuffle=1)) is sentinel


def test_a_named_harness_object_is_used_as_it_is(monkeypatch: pytest.MonkeyPatch, adapter_module: types.ModuleType) -> None:
    sentinel = Marker()
    adapter_module.harness = sentinel  # type: ignore[attr-defined]
    monkeypatch.setenv(HARNESS_VARIABLE, f"{MODULE}:harness")
    assert harness_under_test() is sentinel and build(f"{MODULE}:harness", HarnessOptions(shuffle=2)) is sentinel


def test_a_named_class_is_built_and_is_not_mistaken_for_a_harness_object(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(HARNESS_VARIABLE, "tests.golden.reference_tutor:ReferenceHarness")
    harness = harness_under_test(HarnessOptions(shuffle=33))  # the class has `open` too, as a method: it must be instantiated
    assert isinstance(harness, ReferenceHarness) and harness.shuffle is None  # a constructor of keywords is not a factory of options


def test_a_class_whose_constructor_takes_the_options_gets_them(monkeypatch: pytest.MonkeyPatch, adapter_module: types.ModuleType) -> None:
    class Adapter(Marker):
        def __init__(self, options: HarnessOptions) -> None:
            self.options = options

    adapter_module.Adapter = Adapter  # type: ignore[attr-defined]
    monkeypatch.setenv(HARNESS_VARIABLE, f"{MODULE}:Adapter")
    built = harness_under_test(HarnessOptions(shuffle=5))
    assert isinstance(built, Adapter) and built.options.shuffle == 5


def test_a_name_that_is_neither_a_harness_nor_a_function_is_refused(monkeypatch: pytest.MonkeyPatch, adapter_module: types.ModuleType) -> None:
    adapter_module.value = 42  # type: ignore[attr-defined]
    monkeypatch.setenv(HARNESS_VARIABLE, f"{MODULE}:value")
    with pytest.raises(TypeError, match="neither a harness nor a function"):
        harness_under_test()


def test_what_counts_as_a_factory_of_options() -> None:
    assert takes_options(make_reference_harness) and takes_options(lambda options: options) and takes_options(lambda *args: args)
    assert takes_options(lambda options=None: options)  # an optional parameter still takes them
    assert not takes_options(lambda: None) and not takes_options(lambda *, shuffle=None: shuffle)
    assert not takes_options(42)  # a value that cannot be called with a signature is not a factory


def test_a_name_that_does_not_exist_is_an_error_and_not_a_silent_reference(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(HARNESS_VARIABLE, "tests.golden.reference_tutor:no_such_harness")
    with pytest.raises(AttributeError):
        harness_under_test()
