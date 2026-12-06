"""The import contracts of the speech engines, each shown to fail on a planted import (006-voice VOX-D26, T031, T033, T036, T107b).

`.importlinter` holds four contracts (faster-whisper, Kokoro, onnxruntime and numpy, LiveKit). A miniature tree with the adapters' module names is
built with the imports that are allowed, each contract of the real file is run alone on it (it must be KEPT), and then with one planted import
(it must be BROKEN). The configuration of the tree is cut from the real file, so an edit of a contract there is what is tested here.
"""

from __future__ import annotations

import configparser
import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
PACKAGE = "socratic_ai_tutor"
LINT_IMPORTS = Path(sys.executable).with_name("lint-imports")
pytestmark = pytest.mark.skipif(not LINT_IMPORTS.exists(), reason="import-linter is not installed (uv sync --extra dev)")

ASR, TTS, VAD = "voice/adapters/asr_faster_whisper", "voice/adapters/tts_kokoro", "voice/adapters/vad_silero"
ROOM, TOKENS = "voice/adapters/transport_livekit", "voice/adapters/livekit_tokens"

CONTRACTS = (
    "faster-whisper-only-in-its-recognizer",
    "kokoro-only-in-its-synthesizer",
    "onnx-and-numpy-only-in-the-speech-adapters",
    "livekit-only-in-its-wrapper-and-token-issuer",
)

TREE_FILES = (
    "voice/domain/__init__", "voice/application/__init__", "voice/adapters/__init__", ASR, TTS, VAD, ROOM, TOKENS,
    "voice/adapters/model_pin", "voice/adapters/transport_platform", "tutoring/domain/__init__", "tutoring/application/__init__",
    "tutoring/adapters/__init__", "shared/__init__", "platform/adapters/__init__",
)

ALLOWED = {
    ASR: "import numpy\nfrom faster_whisper import WhisperModel\n",
    TTS: "from kokoro import KModel, KPipeline\n",
    VAD: "import numpy\nimport onnxruntime\n",
    ROOM: "from livekit import rtc\n",
    TOKENS: "from livekit import api\n",
}

# (contract, module, planted line)
PLANTED = [
    ("faster-whisper-only-in-its-recognizer", "voice/adapters/transport_livekit", "import faster_whisper"),
    ("faster-whisper-only-in-its-recognizer", "voice/application/planted", "from faster_whisper import WhisperModel"),
    ("faster-whisper-only-in-its-recognizer", TTS, "import ctranslate2"),
    ("faster-whisper-only-in-its-recognizer", "tutoring/adapters/planted", "import faster_whisper.transcribe"),
    ("kokoro-only-in-its-synthesizer", ASR, "import kokoro"),
    ("kokoro-only-in-its-synthesizer", "voice/domain/planted", "from kokoro import KPipeline"),
    ("kokoro-only-in-its-synthesizer", TTS, "import misaki"),
    ("kokoro-only-in-its-synthesizer", TTS, "import torch"),
    ("kokoro-only-in-its-synthesizer", "shared/planted", "import spacy"),
    ("onnx-and-numpy-only-in-the-speech-adapters", TTS, "import numpy"),
    ("onnx-and-numpy-only-in-the-speech-adapters", ASR, "import onnxruntime"),
    ("onnx-and-numpy-only-in-the-speech-adapters", "voice/application/planted", "import numpy as np"),
    ("onnx-and-numpy-only-in-the-speech-adapters", ROOM, "import silero_vad"),
    ("onnx-and-numpy-only-in-the-speech-adapters", "tutoring/domain/planted", "import numpy"),
    ("livekit-only-in-its-wrapper-and-token-issuer", VAD, "from livekit import rtc"),
    ("livekit-only-in-its-wrapper-and-token-issuer", "voice/adapters/transport_platform", "import livekit"),
    ("livekit-only-in-its-wrapper-and-token-issuer", "voice/domain/planted", "from livekit import api"),
    ("livekit-only-in-its-wrapper-and-token-issuer", "platform/adapters/planted", "import livekit.rtc"),
]


def real_config() -> configparser.ConfigParser:
    config = configparser.ConfigParser(interpolation=None)
    config.read(ROOT / ".importlinter", encoding="utf-8")
    return config


def build_tree(base: Path, planted: dict[str, str] | None = None) -> Path:
    tree = base / "tree"
    for place in TREE_FILES:
        path = tree / PACKAGE / f"{place}.py"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(ALLOWED.get(place, ""), encoding="utf-8")
    (tree / PACKAGE / "__init__.py").write_text("", encoding="utf-8")
    for place, line in (planted or {}).items():
        path = tree / PACKAGE / f"{place}.py"
        path.parent.mkdir(parents=True, exist_ok=True)
        before = path.read_text(encoding="utf-8") if path.exists() else ""
        path.write_text(before + line + "\n", encoding="utf-8")
    for directory in [tree / PACKAGE, *(d for d in (tree / PACKAGE).rglob("*") if d.is_dir())]:
        (directory / "__init__.py").touch()
    return tree


def run_contract(base: Path, name: str, planted: dict[str, str] | None = None) -> subprocess.CompletedProcess[str]:
    tree = build_tree(base, planted)
    real = real_config()
    cut = configparser.ConfigParser(interpolation=None)
    cut["importlinter"] = {"root_package": PACKAGE, "include_external_packages": "True"}
    cut[f"importlinter:contract:{name}"] = dict(real[f"importlinter:contract:{name}"])
    config = base / "contract.ini"
    with config.open("w", encoding="utf-8") as handle:
        cut.write(handle)
    env = {**os.environ, "PYTHONPATH": str(tree), "PYTHONDONTWRITEBYTECODE": "1"}
    return subprocess.run([str(LINT_IMPORTS), str(config)], cwd=base, capture_output=True, text=True, env=env, check=False)


def test_the_four_contracts_are_in_the_file() -> None:
    sections = {name.removeprefix("importlinter:contract:") for name in real_config().sections()}
    assert set(CONTRACTS) <= sections


@pytest.mark.parametrize("name", CONTRACTS)
def test_the_miniature_tree_with_only_the_allowed_imports_keeps_the_contract(tmp_path: Path, name: str) -> None:
    result = run_contract(tmp_path, name)
    assert result.returncode == 0, result.stdout + result.stderr
    assert "Contracts: 1 kept, 0 broken" in result.stdout


@pytest.mark.parametrize(("name", "module", "line"), PLANTED, ids=[f"{n}:{m}:{line}" for n, m, line in PLANTED])
def test_a_planted_import_breaks_the_contract(tmp_path: Path, name: str, module: str, line: str) -> None:
    result = run_contract(tmp_path, name, {module: line})
    assert result.returncode == 1 and "BROKEN" in result.stdout and "Contracts: 0 kept, 1 broken" in result.stdout, result.stdout + result.stderr


def test_every_speech_contract_is_broken_by_at_least_one_planted_import() -> None:
    assert {name for name, _, _ in PLANTED} == set(CONTRACTS)


def test_each_allowed_adapter_import_is_named_by_its_contract_and_nothing_wider() -> None:
    config = real_config()
    for name in CONTRACTS:
        section = config[f"importlinter:contract:{name}"]
        assert section["type"] == "forbidden" and section["source_modules"].split() == [PACKAGE]
        ignored = section["ignore_imports"].split("\n")
        assert all(line.strip().startswith(f"{PACKAGE}.voice.adapters.") for line in ignored if line.strip())
