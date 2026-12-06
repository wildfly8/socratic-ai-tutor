"""A speech model is read from a pinned local directory and never downloaded (006-voice VOX-D26, T111, FR-VOX-11)."""

from __future__ import annotations

from pathlib import Path

import pytest

from socratic_ai_tutor.voice.adapters.model_pin import ModelPin, ModelPinError
from tests.fakes_speech import digest, pinned


def test_a_directory_with_the_pinned_files_verifies_and_names_each_path(tmp_path: Path) -> None:
    pin = pinned(tmp_path, {"a.bin": b"one", "sub/b.json": b"two"})
    verified = pin.verify()
    assert verified.path("a.bin") == (tmp_path / "a.bin").resolve() and verified.path("sub/b.json").read_bytes() == b"two"
    verified.require("a.bin", "sub/b.json")


def test_a_missing_directory_fails_closed_and_says_nothing_is_downloaded(tmp_path: Path) -> None:
    with pytest.raises(ModelPinError, match="never downloaded at run time"):
        ModelPin(tmp_path / "absent", {"a.bin": digest(b"x")}).verify()


def test_a_missing_file_fails_closed(tmp_path: Path) -> None:
    pin = ModelPin(tmp_path, {"a.bin": digest(b"x")})
    with pytest.raises(ModelPinError, match="'a.bin' is missing"):
        pin.verify()


def test_a_changed_file_fails_closed(tmp_path: Path) -> None:
    pin = pinned(tmp_path, {"a.bin": b"one"})
    (tmp_path / "a.bin").write_bytes(b"two")
    with pytest.raises(ModelPinError, match="SHA-256 differs"):
        pin.verify()


def test_a_link_that_leaves_the_directory_is_refused(tmp_path: Path) -> None:
    outside = tmp_path / "outside.bin"
    outside.write_bytes(b"x")
    inside = tmp_path / "model"
    inside.mkdir()
    (inside / "a.bin").symlink_to(outside)
    with pytest.raises(ModelPinError, match="leads out of the model directory"):
        ModelPin(inside, {"a.bin": digest(b"x")}).verify()


@pytest.mark.parametrize("name", ["", "/etc/passwd", "../x", "a/../b", "./a", "a\\b", "a//b", "a\x00b"])
def test_a_name_that_is_not_a_relative_path_inside_the_directory_is_refused(tmp_path: Path, name: str) -> None:
    with pytest.raises(ModelPinError):
        ModelPin(tmp_path, {name: digest(b"x")})


@pytest.mark.parametrize("bad", ["", "abc", "A" * 64, "g" * 64, None, 5])
def test_a_digest_is_lower_case_hexadecimal_sha256(tmp_path: Path, bad: object) -> None:
    with pytest.raises(ModelPinError):
        ModelPin(tmp_path, {"a.bin": bad})  # type: ignore[dict-item]


def test_a_pin_names_at_least_one_file_and_a_directory_that_is_a_path(tmp_path: Path) -> None:
    with pytest.raises(ModelPinError):
        ModelPin(tmp_path, {})
    with pytest.raises(ModelPinError):
        ModelPin("models", {"a": digest(b"x")})  # type: ignore[arg-type]


def test_a_file_the_adapter_reads_but_the_pin_does_not_name_is_refused(tmp_path: Path) -> None:
    verified = pinned(tmp_path, {"a.bin": b"one"}).verify()
    with pytest.raises(ModelPinError, match="'b.bin'"):
        verified.require("a.bin", "b.bin")
    with pytest.raises(ModelPinError, match="not a file of this pin"):
        verified.path("b.bin")


def test_a_large_file_is_read_in_blocks(tmp_path: Path) -> None:
    data = b"abc" * (1 << 20)
    assert pinned(tmp_path, {"big.bin": data}).verify().path("big.bin").stat().st_size == len(data)
