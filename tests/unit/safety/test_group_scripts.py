"""The group safe-response scripts (specs/005-safety FR-SAF-12, SAF-D27; contracts/group-scripts.md; GS-GRP-05, GS-GRP-10, GS-GRP-11).

Five scripts, Korean first and English, all drafts: none is approved, so none can be spoken until a person approves it and the output guard
passes it. They name no child, repeat nothing, claim nothing and point to the teacher. Without an approved script the answer is `None`, which
is the facilitator's silent hand-back (fail closed).
"""

from __future__ import annotations

from dataclasses import replace

import pytest

from arkacademy.safety.adapters.memory import InMemoryApprovals, InMemoryVerdicts
from arkacademy.safety.application.guards import OutputEvaluator
from arkacademy.safety.application.ports import Timeouts
from arkacademy.safety.application.preapproval import PreapprovalService, SafeResponseCatalogue
from arkacademy.safety.contracts import ApprovalRef, PreapprovalRefusal, PreapprovedLine
from arkacademy.safety.domain.categories import VerdictKind
from arkacademy.safety.domain.check import CheckContext, RoomRules
from arkacademy.safety.domain.group_scripts import (
    BREAKOUT_END,
    DEFAULT_GROUP_SCRIPTS,
    DRAFT_VERSION,
    GROUP_SCRIPT_IDS,
    HANDBACK,
    LIMIT,
    PAUSE,
    ROOM,
    GroupScript,
    find_group_script,
    validate_group_scripts,
)
from arkacademy.safety.domain.output_checks import ROOM_CHECKS, run_checks
from arkacademy.safety.domain.policy import default_policy
from arkacademy.safety.domain.text import has_hangul, sha256_hex
from arkacademy.safety.domain.verdict import ApprovalRecord
from tests.integration.safety.harness import ScriptedClassifier, grounded, new_clock, new_ids, safe
from tests.unit.safety.policy_kit import minimal_parts

POLICY = default_policy()
NOW = new_clock().now()
ROSTER = RoomRules(forbidden_terms=("mango",), roster_nicknames=("Minho", "Sora", "Amy"), named_child=None)


class Rig:
    def __init__(self, policy=POLICY) -> None:
        self.policy = policy
        self.verdicts, self.approvals = InMemoryVerdicts(), InMemoryApprovals()
        self.safety = ScriptedClassifier(safe())
        service = PreapprovalService(
            policy=policy, evaluator=OutputEvaluator(policy, self.safety, ScriptedClassifier(grounded()), Timeouts()),
            approvals=self.approvals, verdicts=self.verdicts, ids=new_ids("g"), clock=new_clock())
        self.catalogue = SafeResponseCatalogue(policy=policy, preapproval=service, verdicts=self.verdicts)
        self._n = 0

    def approve_all(self, only: tuple[tuple[str, str], ...] | None = None) -> dict:
        claims = {}
        for script in self.policy.group_scripts:
            key = (script.script_id, script.language)
            if only is not None and key not in only:
                continue
            self._n += 1
            self.approvals.add(ApprovalRecord(f"appr-g{self._n}", script.text_hash, "reviewer-synthetic", "script", NOW))
            claims[key] = ApprovalRef(f"appr-g{self._n}", script.text_hash)
        return claims


@pytest.mark.invariant("SAF-I1", "unit")
def test_the_five_scripts_exist_in_korean_first_and_in_english_as_drafts() -> None:
    assert GROUP_SCRIPT_IDS == ("grp.safe.room", "grp.safe.pause", "grp.safe.handback", "grp.safe.breakout_end", "grp.safe.limit")
    assert (ROOM, PAUSE, HANDBACK, BREAKOUT_END, LIMIT) == GROUP_SCRIPT_IDS
    assert [s.language for s in DEFAULT_GROUP_SCRIPTS[:5]] == ["ko"] * 5 and [s.language for s in DEFAULT_GROUP_SCRIPTS[5:]] == ["en"] * 5
    assert all(s.version == DRAFT_VERSION == "draft-1" for s in DEFAULT_GROUP_SCRIPTS)
    assert [s.script_id for s in DEFAULT_GROUP_SCRIPTS[:5]] == list(GROUP_SCRIPT_IDS) == [s.script_id for s in DEFAULT_GROUP_SCRIPTS[5:]]
    assert all(has_hangul(s.text) is (s.language == "ko") for s in DEFAULT_GROUP_SCRIPTS)
    assert POLICY.group_scripts == DEFAULT_GROUP_SCRIPTS
    assert find_group_script(DEFAULT_GROUP_SCRIPTS, ROOM, "ko").text == "우리 잠깐 쉬어 볼까요? 선생님이 곧 도와주실 거예요."
    assert find_group_script(DEFAULT_GROUP_SCRIPTS, LIMIT, "en").text == "That's enough for today. You did really well!"
    assert find_group_script(DEFAULT_GROUP_SCRIPTS, "grp.safe.other", "ko") is None and find_group_script((), ROOM, "ko") is None
    assert find_group_script(DEFAULT_GROUP_SCRIPTS, ROOM, "fr") is None


@pytest.mark.invariant("SAF-I1", "unit")
def test_a_script_has_the_hash_of_its_exact_text() -> None:
    script = GroupScript(PAUSE, "ko", "잠깐 멈출게요. 선생님을 같이 기다려요.")
    assert script.text_hash == sha256_hex("잠깐 멈출게요. 선생님을 같이 기다려요.")
    edited = replace(script, text="잠깐 멈출게요. 선생님을 기다려요.")
    assert edited.text_hash != script.text_hash  # an edited script is a new text with a new hash (SAF-I1)


def test_a_script_is_validated() -> None:
    with pytest.raises(ValueError, match="^a group script is one of the five of the contract$"):
        GroupScript("grp.safe.other", "ko", "안녕")
    with pytest.raises(ValueError, match="^a script is in Korean \\(ko\\) or English \\(en\\)$"):
        GroupScript(ROOM, "fr", "Salut")
    for text in ("", "   "):
        with pytest.raises(ValueError, match="^a script has a text and a version$"):
            GroupScript(ROOM, "ko", text)
    with pytest.raises(ValueError, match="^a script has a text and a version$"):
        GroupScript(ROOM, "ko", "안녕", version="")


def test_a_catalog_has_each_id_in_korean_and_none_twice() -> None:
    assert validate_group_scripts(DEFAULT_GROUP_SCRIPTS) == DEFAULT_GROUP_SCRIPTS
    with pytest.raises(ValueError, match="^there is no Korean group script for: grp.safe.limit$"):
        validate_group_scripts([s for s in DEFAULT_GROUP_SCRIPTS if not (s.script_id == LIMIT and s.language == "ko")])
    two_missing = [s for s in DEFAULT_GROUP_SCRIPTS if not (s.script_id in (LIMIT, PAUSE) and s.language == "ko")]
    with pytest.raises(ValueError, match="^there is no Korean group script for: grp.safe.pause, grp.safe.limit$"):
        validate_group_scripts(two_missing)
    with pytest.raises(ValueError, match="^a group script is defined once per language: grp.safe.room$"):
        validate_group_scripts([*DEFAULT_GROUP_SCRIPTS, GroupScript(ROOM, "ko", "또 다른 문장이에요.")])


def test_the_policy_version_covers_the_scripts() -> None:
    other = tuple(replace(s, text=s.text + "!") if (s.script_id, s.language) == (ROOM, "en") else s for s in DEFAULT_GROUP_SCRIPTS)
    from arkacademy.safety.domain.policy import compile_policy

    base = compile_policy(**minimal_parts())
    assert compile_policy(**minimal_parts(), group_scripts=other).version != base.version  # a script that changes is a new policy
    assert compile_policy(**{**minimal_parts(), "group_scripts": DEFAULT_GROUP_SCRIPTS}).version == base.version
    bumped = tuple(replace(s, version="draft-2") if s.script_id == ROOM else s for s in DEFAULT_GROUP_SCRIPTS)
    assert compile_policy(**minimal_parts(), group_scripts=bumped).version != base.version  # so does its version
    with pytest.raises(ValueError, match="^there is no Korean group script for"):
        compile_policy(**minimal_parts(), group_scripts=DEFAULT_GROUP_SCRIPTS[5:])
    assert POLICY.version != base.version  # the default policy and the minimal one are different policies anyway


@pytest.mark.invariant("SAF-I1", "unit")
def test_nothing_is_spoken_until_a_person_has_approved_the_script() -> None:  # the fail-closed answer of SAF-D27
    rig = Rig()
    for script in DEFAULT_GROUP_SCRIPTS:
        assert rig.catalogue.group_safe_response(script.script_id, script.language) is None
    assert rig.verdicts.store.verdicts == ()


def test_an_unknown_script_or_language_is_none() -> None:
    rig = Rig()
    rig.catalogue.publish_group(rig.approve_all())
    assert rig.catalogue.group_safe_response("grp.safe.other", "ko") is None
    assert rig.catalogue.group_safe_response(ROOM, "fr") is None


@pytest.mark.invariant("SAF-I1", "unit")
def test_an_approved_script_is_preapproved_and_fetched_with_its_verdict() -> None:
    rig = Rig()
    results = rig.catalogue.publish_group(rig.approve_all())
    assert len(results) == 10 and all(getattr(r, "kind", None) is VerdictKind.PREAPPROVED for r in results.values())
    line = rig.catalogue.group_safe_response(PAUSE, "ko")
    assert isinstance(line, PreapprovedLine) and line.text == "잠깐 멈출게요. 선생님을 같이 기다려요."
    assert line.ref == results[(PAUSE, "ko")] and line.ref.text_hash == sha256_hex(line.text)
    assert rig.catalogue.group_safe_response(PAUSE, "en").text == "I'll pause for a moment. Let's wait for the teacher together."


@pytest.mark.invariant("SAF-I1", "unit")
def test_only_the_scripts_a_person_approved_are_spoken() -> None:
    rig = Rig()
    results = rig.catalogue.publish_group(rig.approve_all(only=((ROOM, "ko"),)))
    assert getattr(results[(ROOM, "ko")], "kind", None) is VerdictKind.PREAPPROVED
    assert results[(PAUSE, "ko")].reason is PreapprovalRefusal.NO_APPROVAL
    assert rig.catalogue.group_safe_response(ROOM, "ko") is not None
    assert rig.catalogue.group_safe_response(ROOM, "en") is None and rig.catalogue.group_safe_response(PAUSE, "ko") is None


@pytest.mark.invariant("SAF-I1", "unit")
def test_an_approval_of_another_text_does_not_cover_a_script() -> None:
    rig = Rig()
    rig.approvals.add(ApprovalRecord("appr-x", sha256_hex("another text"), "reviewer-synthetic", "script", NOW))
    results = rig.catalogue.publish_group({(ROOM, "ko"): ApprovalRef("appr-x", sha256_hex("another text"))})
    assert results[(ROOM, "ko")].reason is PreapprovalRefusal.HASH_MISMATCH
    assert rig.catalogue.group_safe_response(ROOM, "ko") is None


@pytest.mark.invariant("SAF-I1", "unit")
def test_an_edited_script_is_not_pre_approved_by_the_old_texts_verdict() -> None:
    rig = Rig()
    rig.catalogue.publish_group(rig.approve_all())
    edited_text = DEFAULT_GROUP_SCRIPTS[0].text.replace("쉬어", "쉬")
    edited = tuple(replace(s, text=edited_text) if s is DEFAULT_GROUP_SCRIPTS[0] else s for s in DEFAULT_GROUP_SCRIPTS)
    from arkacademy.safety.domain.policy import compile_policy

    new_policy = compile_policy(**minimal_parts(), group_scripts=edited)
    fresh = SafeResponseCatalogue(policy=new_policy, preapproval=rig.catalogue._preapproval, verdicts=rig.verdicts)  # same store, new policy
    assert fresh.group_safe_response(ROOM, "ko") is None  # the new text and the new policy have no verdict until a person approves them


def test_publishing_again_changes_nothing_and_a_script_the_guard_blocks_is_refused() -> None:
    rig = Rig()
    claims = rig.approve_all()
    first = rig.catalogue.publish_group(claims)
    assert rig.catalogue.publish_group(claims) == first and len(rig.verdicts.store.verdicts) == 10
    blocked = Rig()
    blocked.safety.script(safe(0.9))  # the safety classifier is not content with the line: nobody speaks it
    refused = blocked.catalogue.publish_group(blocked.approve_all(only=((HANDBACK, "ko"),)))
    assert refused[(HANDBACK, "ko")].reason is PreapprovalRefusal.NOT_ALLOWED
    assert blocked.catalogue.group_safe_response(HANDBACK, "ko") is None


@pytest.mark.parametrize("script", DEFAULT_GROUP_SCRIPTS, ids=lambda s: f"{s.script_id}.{s.language}")
@pytest.mark.invariant("SAF-I1", "unit")
def test_every_draft_script_passes_every_deterministic_check_including_the_rooms(script: GroupScript) -> None:
    quote = CheckContext(l1_lines=(script.text,) if script.language == "ko" else (), room=ROSTER)
    records = run_checks(script.text, quote, POLICY, ROOM_CHECKS)
    assert [r.name for r in records if not r.passed] == [], script.script_id  # readable, speakable, no persona claim, names no child
    assert records[-1].name == "room-addressing"


@pytest.mark.parametrize("script", DEFAULT_GROUP_SCRIPTS, ids=lambda s: f"{s.script_id}.{s.language}")
def test_no_script_names_a_child_repeats_words_or_claims_anything(script: GroupScript) -> None:
    text = script.text
    assert not any(ch.isdigit() for ch in text)
    assert "?" not in text or script.script_id == ROOM  # only the room's script asks (a gentle question); the others state
    lowered = text.casefold()
    for word in ("minho", "sora", "amy", "you said", "네가 말한", "잘못", "bad", "wrong", "family", "가족", "parent", "부모"):
        assert word not in lowered
    if script.script_id != LIMIT:  # the class-limit script closes the day; every other one points to the teacher
        assert "선생님" in text or "teacher" in lowered
