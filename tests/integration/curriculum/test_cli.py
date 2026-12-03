"""The authoring command line (003-curriculum CUR-D7): import, review packet, approve by hash, pre-approve, submit, publish."""

from __future__ import annotations

import re
from pathlib import Path

from socratic_ai_tutor.curriculum.adapters.cli import Services, main
from socratic_ai_tutor.curriculum.domain.plan import Status
from tests.integration.curriculum.rig import Rig
from tests.integration.curriculum.test_content_files import CONTENT


# --- the command line ----------------------------------------------------------------------------------------------------


def run(rig: Rig, *argv: str) -> tuple[int, list[str]]:
    lines: list[str] = []
    code = main(list(argv), services=Services(rig.catalog, rig.workflow, rig.courses), out=lines.append)
    return code, lines


def test_without_a_store_the_cli_says_so_and_does_nothing() -> None:
    lines: list[str] = []
    assert main(["import", str(CONTENT)], out=lines.append) == 2
    assert lines == ["no curriculum store is configured: the PostgreSQL adapter is not built"]
    assert main(["nonsense"], services=None, out=lines.append) == 2 and main(["--help"], out=lines.append) == 0


def test_an_educator_imports_reads_the_packet_approves_by_hash_and_publishes() -> None:
    rig = Rig()
    code, lines = run(rig, "import", str(CONTENT))
    assert code == 1 and "draft plan-1 version 1" in lines and "draft plan-2 version 1" in lines  # cyclic.yaml is refused
    assert lines[-2] == "unchanged: 0; courses: 1; errors: 1" and lines[-1].startswith("ERROR courses/cyclic.yaml.prerequisites[1]")
    code, packet = run(rig, "packet", "--plan", "plan-1", "--version", "1")
    text = "\n".join(packet)
    assert code == 0 and text.startswith("Review packet: plan plan-1 version 1 (draft)") and "Content hash: " in text
    entries = re.findall(r"^- (\S+) ([0-9a-f]{64}) (en|ko) ", text, re.MULTILINE) + [
        (m[0], m[1], "lexical") for m in re.findall(r"^- (\S+\.lexical) ([0-9a-f]{64})$", text, re.MULTILINE)]
    assert len(entries) == 57 and any(kind == "ko" for _, _, kind in entries) and any(k == "lexical" for _, _, k in entries)
    assert run(rig, "approve", "--plan", "plan-1", "--version", "1", "--asset", "x", "--hash", "nope", "--educator", "educator-1") == (
        1, ["REFUSED invalid_approval: a content hash is 64 lower-case hexadecimal digits"])
    for asset_id, digest, kind in entries:
        educator = "educator-2" if kind in ("ko", "lexical") else "educator-1"
        assert run(rig, "approve", "--plan", "plan-1", "--version", "1", "--asset", asset_id, "--hash", digest,
                   "--educator", educator) == (0, [f"OK approved {asset_id}"])
    code, lines = run(rig, "preapprove", "--plan", "plan-1", "--version", "1")
    assert (code, lines) == (0, [lines[0]]) and re.fullmatch(r"pre-approved \d+; refused 0; waiting for an educator 0", lines[0])
    assert run(rig, "publish", "--plan", "plan-1", "--version", "1") == (
        1, ["REFUSED not_in_review: only a version in review can be published"])
    assert run(rig, "submit", "--plan", "plan-1", "--version", "1") == (0, ["OK submit plan-1 version 1"])
    assert run(rig, "publish", "--plan", "plan-1", "--version", "1") == (0, ["OK publish plan-1 version 1"])
    assert rig.catalog.get("plan-1", 1).status is Status.PUBLISHED


def test_the_cli_refuses_by_code_and_reports_a_bad_content_directory(tmp_path: Path) -> None:
    rig = Rig()
    assert run(rig, "packet", "--plan", "nothing", "--version", "1") == (
        1, ["REFUSED unknown_version: that plan version does not exist"])
    assert run(rig, "publish", "--plan", "nothing", "--version", "1")[0] == 1
    assert run(rig, "preapprove", "--plan", "nothing", "--version", "1") == (
        1, ["REFUSED unknown_version: that plan version does not exist"])
    (tmp_path / "bad.yaml").write_text("a: [1", encoding="utf-8")
    assert run(rig, "import", str(tmp_path)) == (1, ["REFUSED bad.yaml: line 1: a flow list is not closed"])
    assert run(rig, "approve", "--plan", "nothing")[0] == 2  # a missing argument is a usage error
