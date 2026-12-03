"""Which tutoring harness the golden evidence drives (specs/007-evaluation contracts/tutoring-harness.md, T044).

`SOCRATIC_AI_TUTOR_GOLDEN_HARNESS=module:attribute` names `001-tutoring`'s adapter. The attribute is a `TutoringHarness` (an object with `open`), a
function of no argument that returns one, or a `HarnessFactory` (a function of one `HarnessOptions`: the only form that can be given
recordings and a shuffle seed, which the replay evidence of EVL-P2 needs). With nothing named the evidence runs on the reference harness
(`reference_tutor.py`), so every test that uses `harness_under_test` runs now and runs unchanged against the adapter.
"""

from __future__ import annotations

import importlib
import inspect
import os
from typing import Any

from socratic_ai_tutor.evaluation.contracts import HarnessOptions, TutoringHarness

HARNESS_VARIABLE = "SOCRATIC_AI_TUTOR_GOLDEN_HARNESS"
POSITIONAL = (inspect.Parameter.POSITIONAL_ONLY, inspect.Parameter.POSITIONAL_OR_KEYWORD, inspect.Parameter.VAR_POSITIONAL)


def wired_target() -> str | None:
    """`module:attribute` of the harness named in the environment, or none."""
    return os.environ.get(HARNESS_VARIABLE) or None


def takes_options(function: Any) -> bool:
    """Whether a callable accepts the options (any positional parameter): a `HarnessFactory`, as against a function of no argument."""
    try:
        parameters = inspect.signature(function).parameters.values()
    except (TypeError, ValueError):
        return False
    return any(parameter.kind in POSITIONAL for parameter in parameters)


def build(target: str, options: HarnessOptions) -> TutoringHarness:
    """The harness `target` names, built with `options` where it is a factory; a harness object is used as it is."""
    module_name, _, attribute = target.partition(":")
    value = getattr(importlib.import_module(module_name), attribute)
    if hasattr(value, "open") and not inspect.isclass(value):
        return value  # type: ignore[no-any-return]  (a harness object; a class is built like any function that makes one)
    if not callable(value):
        raise TypeError(f"{HARNESS_VARIABLE} names something that is neither a harness nor a function that makes one")
    return value(options) if takes_options(value) else value()  # type: ignore[no-any-return]


def wired_harness(options: HarnessOptions = HarnessOptions()) -> TutoringHarness | None:  # noqa: B008  (a frozen value)
    """The adapter's harness built with `options`, or none when no adapter is named."""
    target = wired_target()
    return None if target is None else build(target, options)


def reference_harness(options: HarnessOptions = HarnessOptions()) -> TutoringHarness:  # noqa: B008  (a frozen value)
    from tests.golden.reference_tutor import make_reference_harness  # the reference is test code: imported when it is used

    return make_reference_harness(options)


def harness_under_test(options: HarnessOptions = HarnessOptions()) -> TutoringHarness:  # noqa: B008  (a frozen value)
    """The adapter's harness when one is named, else the reference harness: the subject of the evidence that runs on both."""
    wired = wired_harness(options)
    return reference_harness(options) if wired is None else wired
