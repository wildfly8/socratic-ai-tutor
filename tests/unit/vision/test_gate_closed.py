"""FR-VIS-1, VIS-D1: the gate is closed in the pilot build. The voice gateway has no vision route, and the client never asks for
the camera. These tests are a tripwire, not a proof: opening the gate for any deployment runs only on the owner's word
(AGENTS.md), so the day a route or a camera request is added, they fail on purpose and are amended with that word."""

from __future__ import annotations

import ast
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
# Anything that can reach a camera. The microphone is allowed (the talk screen needs it): `getUserMedia` only with a literal audio
# request, checked by `camera_requests_in`; every other way to a video track is listed here.
CAMERA_TOKENS = ("enumerateDevices", "ImageCapture", "camera=(self)", "facingMode", "getVideoTracks", "getDisplayMedia", "captureStream",
                 "<video", "'video'", '"video"')
GET_USER_MEDIA = re.compile(r"getUserMedia\s*\(")


def call_arguments(text: str, start: int) -> str:
    """The text of a call's arguments, from just after its opening parenthesis to the matching closing one (at most 400
    characters; an unbalanced call yields what follows)."""
    depth = 1
    for index in range(start, min(len(text), start + 400)):
        depth += {"(": 1, ")": -1}.get(text[index], 0)
        if depth == 0:
            return text[start:index]
    return text[start:start + 400]


def camera_requests_in(text: str) -> list[str]:
    """What in a source file could ask for the camera: a listed token, or a `getUserMedia` call whose argument is not a literal
    object that names `audio` and does not mention `video`."""
    found = [token for token in CAMERA_TOKENS if token in text]
    for call in GET_USER_MEDIA.finditer(text):
        arguments = call_arguments(text, call.end()).strip()
        if not (arguments.startswith("{") and "audio" in arguments and "video" not in arguments.lower()):
            found.append("getUserMedia without a literal audio-only request")
    return found


def vision_imports_in(source: str) -> list[str]:
    found: list[str] = []
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            found += [a.name for a in node.names if a.name.split(".")[:2] == ["socratic_ai_tutor", "vision"]]
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and (node.module or "").split(".")[:2] == ["socratic_ai_tutor", "vision"]:
            found.append(node.module or "")
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module == "socratic_ai_tutor" and any(a.name == "vision" for a in node.names):
            found.append("socratic_ai_tutor.vision")
    return found


def test_the_scan_sees_every_way_to_import_the_vision_context() -> None:
    assert vision_imports_in("import socratic_ai_tutor.vision.application.route") == ["socratic_ai_tutor.vision.application.route"]
    assert vision_imports_in("from socratic_ai_tutor.vision.contracts import Cue") == ["socratic_ai_tutor.vision.contracts"]
    assert vision_imports_in("from socratic_ai_tutor import vision") == ["socratic_ai_tutor.vision"]
    assert vision_imports_in("from socratic_ai_tutor.voice import x\nimport asyncio\nfrom . import vision") == []


def test_the_voice_gateway_has_no_vision_route_while_the_gate_is_closed() -> None:
    voice = ROOT / "src" / "socratic_ai_tutor" / "voice"
    files = list(voice.rglob("*.py"))
    assert files, "the scan would pass vacuously"
    offenders = {p.relative_to(ROOT).as_posix(): vision_imports_in(p.read_text(encoding="utf-8")) for p in files}
    assert {k: v for k, v in offenders.items() if v} == {}, "a vision route in the gateway: the gate is the owner's to open (AGENTS.md)"


# The client's own files: what a person wrote. Build output and installed packages are not scanned (a minified React bundle
# names the `video` element; the build is produced from the sources that are scanned), nor is the generated lockfile.
SKIPPED_DIRS = frozenset({"node_modules", "dist", "build", "coverage", ".vite", "test-results", "playwright-report"})
SCANNED_SUFFIXES = frozenset({".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs", ".html", ".json", ".toml", ".conf", ".css", ".svg"})
GENERATED = frozenset({"package-lock.json"})


def client_sources(web: Path) -> list[Path]:
    return sorted(p for p in web.rglob("*") if p.is_file() and p.suffix in SCANNED_SUFFIXES and p.name not in GENERATED
                  and not SKIPPED_DIRS & set(p.relative_to(web).parts))


def test_the_scan_reads_the_clients_own_files_and_not_build_output_or_packages(tmp_path: Path) -> None:
    for name in ("src/main.tsx", "src/audio/worklet.js", "tools/check.mjs", "tools/check.cjs", "index.html", "styles/app.css",
                 "public/icon.svg", "vite.config.ts", "package.json", "tsconfig.json"):
        (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / name).write_text("x", encoding="utf-8")
    for name in ("dist/assets/index-abc.js", "node_modules/react/index.js", "build/out.js", "coverage/lcov.json", "package-lock.json",
                 "src/readme.md", "src/logo.png"):
        (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / name).write_text("x", encoding="utf-8")
    assert [p.relative_to(tmp_path).as_posix() for p in client_sources(tmp_path)] == [
        "index.html", "package.json", "public/icon.svg", "src/audio/worklet.js", "src/main.tsx", "styles/app.css",
        "tools/check.cjs", "tools/check.mjs", "tsconfig.json", "vite.config.ts"]


def test_the_client_never_asks_for_the_camera_while_the_gate_is_closed() -> None:
    web = ROOT / "web"
    if not web.is_dir():
        pytest.skip("web/ does not exist yet; this runs as soon as the client does")
    sources = client_sources(web)
    assert sources, "the scan would pass vacuously"
    offenders = {p.relative_to(ROOT).as_posix(): found for p in sources if (found := camera_requests_in(p.read_text(encoding="utf-8", errors="ignore")))}
    assert offenders == {}, "the client asks for the camera: the gate is the owner's to open (AGENTS.md)"


@pytest.mark.parametrize("source", [
    "navigator.mediaDevices.getUserMedia({ audio: true })",
    "navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: true, noiseSuppression: true, channelCount: 1 } })",
    "await navigator.mediaDevices.getUserMedia(\n  { audio: { sampleRate: 16000 } },\n)",
    "const track: MediaStreamTrack = stream.getAudioTracks()[0]",
    "",
])
def test_the_microphone_is_not_a_camera_request(source: str) -> None:
    assert camera_requests_in(source) == []


@pytest.mark.parametrize("source", [
    "navigator.mediaDevices.getUserMedia({ video: true })",
    "navigator.mediaDevices.getUserMedia({ audio: true, video: true })",
    "navigator.mediaDevices.getUserMedia({ audio: true, VIDEO: { facingMode: 'user' } })",
    "navigator.mediaDevices.getUserMedia(constraints)",
    "navigator.mediaDevices.getUserMedia()",
    "navigator.mediaDevices.getUserMedia ( { video: { width: 640 } } )",
    "stream.getVideoTracks()",
    "navigator.mediaDevices.enumerateDevices()",
    "navigator.mediaDevices.getDisplayMedia({})",
    "new ImageCapture(track)",
    "<video autoPlay />",
    "track.kind === 'video'",
    'track.kind === "video"',
    "Permissions-Policy: camera=(self)",
    "{ facingMode: 'user' }",
    "canvas.captureStream()",
])
def test_every_way_to_the_camera_is_seen(source: str) -> None:
    assert camera_requests_in(source) != []


def test_an_unbalanced_call_is_read_to_a_limit_and_still_judged() -> None:
    assert camera_requests_in("getUserMedia({ audio: true, " + "x" * 1000) == []  # audio only: the rest is beyond the limit
    assert camera_requests_in("getUserMedia({ video: true") != []


# --- the voice context's adapter code: audio only ---------------------------------------------------------------
# The voice connection carries audio and nothing else. In the Python of the voice context no way to a camera, a screen or a frame
# exists: the tokens below are the ones that the client's scan lists, plus the ways an SDK subscribes by itself.
VOICE_CODE_TOKENS = (*CAMERA_TOKENS, "auto_subscribe", "autoSubscribe", "subscribe_all", "SubscribeAll", "VideoFrame", "video_frame", "screen_share")


# The one way the SDK's keyword may appear (owner's approval, 2026-12-06 Pacific): switching the automatic subscription OFF. Without it the LiveKit
# SDK subscribes to every track that is published; with it the room is joined for the learner's audio track only. Any other use of the word
# (`True`, a variable, another value) still fails the scan below.
SAFE_SUBSCRIBE_LITERAL = "auto_subscribe=False"


def test_the_voice_context_has_no_way_to_a_camera_a_screen_or_an_automatic_subscription() -> None:
    voice = ROOT / "src" / "socratic_ai_tutor" / "voice"
    files = list(voice.rglob("*.py"))
    assert len(files) > 5, "the scan would pass vacuously"
    offenders = {
        p.relative_to(ROOT).as_posix(): found
        for p in files
        if (found := [t for t in VOICE_CODE_TOKENS if t in p.read_text(encoding="utf-8").replace(SAFE_SUBSCRIBE_LITERAL, "")])
    }
    assert offenders == {}, "the voice context names a camera, a screen or an automatic subscription: the gate is the owner's to open (AGENTS.md)"


def test_the_platform_room_joins_with_the_automatic_subscription_switched_off() -> None:
    """The allowance above is for one literal, and the wrapper must actually carry it: a room joined without it subscribes to every track."""
    wrapper = ROOT / "src" / "socratic_ai_tutor" / "voice" / "adapters" / "transport_livekit.py"
    assert SAFE_SUBSCRIBE_LITERAL in wrapper.read_text(encoding="utf-8")


def test_no_module_outside_the_vision_context_imports_it() -> None:
    """VIS-D1: the vision route is composed by the owner at the deployment that opens the gate, never imported by another context.
    Tests and the vision context itself are the only readers."""
    source_root = ROOT / "src" / "socratic_ai_tutor"
    files = [p for p in source_root.rglob("*.py") if p.relative_to(source_root).parts[0] != "vision"]
    assert len(files) > 100, "the scan would pass vacuously"
    offenders = {p.relative_to(ROOT).as_posix(): found for p in files if (found := vision_imports_in(p.read_text(encoding="utf-8")))}
    assert offenders == {}, "a context imports the vision context: opening the gate is the owner's word (AGENTS.md)"
