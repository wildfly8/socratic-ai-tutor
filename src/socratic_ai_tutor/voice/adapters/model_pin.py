"""A speech model is read from a pinned local directory and never downloaded (006-voice VOX-D26, T111, FR-VOX-11).

The self-hosted adapters (`asr_faster_whisper`, `tts_kokoro`, `vad_silero`) load model files that the operator put on the host. Each is
built for a `ModelPin`: the directory, taken from configuration, and the SHA-256 of every file the adapter will read, taken from the
configuration too and never from the directory (a digest that lived beside the files would be swapped with them). `verify()` is the only
way to a path: it fails closed, with a typed `ModelPinError` that says which file and why, when the directory is missing, a pinned file
is missing or its digest differs, and the adapters call it before they load anything, at startup. Nothing here, and nothing in an
adapter, opens a network connection: a model that is not on the disk is an error, not a download.
"""

from __future__ import annotations

import hashlib
import re
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

_SHA256 = re.compile(r"[0-9a-f]{64}")
_BLOCK = 1 << 20


class ModelPinError(Exception):
    """A model directory is not what its pin says (missing, incomplete or changed): the adapter must not start. Nothing was loaded."""


class EngineNotInstalled(ModelPinError):
    """The optional `voice-speech` group (`pyproject.toml`) is not installed, so the engine an adapter wraps cannot be imported: it must
    not start."""


def _file_name(name: object) -> str:
    if not isinstance(name, str) or not name or "\\" in name or "\x00" in name:
        raise ModelPinError("a pinned file is named by a relative path with forward slashes")
    path = PurePosixPath(name)
    if path.is_absolute() or ".." in path.parts or "." in path.parts or str(path) != name:
        raise ModelPinError("a pinned file lies inside the model directory: a relative path without '.' or '..'")
    return name


@dataclass(frozen=True)
class ModelPin:
    """A model directory and the digests of the files read from it (SHA-256, lower-case hexadecimal)."""

    directory: Path
    sha256: Mapping[str, str]

    def __post_init__(self) -> None:
        if not isinstance(self.directory, Path):
            raise ModelPinError("the model directory is a path")
        if not self.sha256:
            raise ModelPinError("a pin names at least one file")
        for name, digest in self.sha256.items():
            _file_name(name)
            if not isinstance(digest, str) or not _SHA256.fullmatch(digest):
                raise ModelPinError(f"the digest of {name!r} is a lower-case hexadecimal SHA-256")

    def verify(self) -> VerifiedPin:
        """Read every pinned file once and compare it with its digest. Blocking: an adapter calls it at startup, never per request."""
        directory = self.directory
        if not directory.is_dir():
            raise ModelPinError("the pinned model directory does not exist (models are never downloaded at run time)")
        root = directory.resolve()
        paths: dict[str, Path] = {}
        for name, expected in sorted(self.sha256.items()):
            path = (root / name).resolve()
            if not path.is_relative_to(root):
                raise ModelPinError(f"the pinned file {name!r} leads out of the model directory")
            if not path.is_file():
                raise ModelPinError(
                    f"the pinned file {name!r} is missing from the model directory (models are never downloaded at run time)"
                )
            if _digest(path) != expected:
                raise ModelPinError(f"the pinned file {name!r} is not the file that was pinned (its SHA-256 differs)")
            paths[name] = path
        return VerifiedPin(root, paths)


@dataclass(frozen=True)
class VerifiedPin:
    """The pinned files, each read and found as pinned. Only built by `ModelPin.verify`."""

    directory: Path
    paths: Mapping[str, Path]

    def path(self, name: str) -> Path:
        try:
            return self.paths[name]
        except KeyError:
            raise ModelPinError(f"{name!r} is not a file of this pin") from None

    def require(self, *names: str) -> None:
        """The files the adapter reads must all be in the pin, so that nothing it opens was left out of the verification."""
        missing = [name for name in names if name not in self.paths]
        if missing:
            raise ModelPinError("the pin does not name the files that the adapter reads: " + ", ".join(repr(name) for name in missing))


def _digest(path: Path) -> str:
    sha = hashlib.sha256()
    with path.open("rb") as stream:
        while block := stream.read(_BLOCK):
            sha.update(block)
    return sha.hexdigest()
