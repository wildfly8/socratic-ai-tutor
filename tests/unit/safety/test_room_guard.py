"""The guard in a class room (specs/005-safety FR-SAF-9, SAF-D23, SAF-D25, SAF-D26; invariant SAF-P1 S6; GS-GRP-05, GS-GRP-10).

Every utterance of a room passes the floor locally; the classifier runs only under the permits of every child the track may carry; an
escalation is attributed only for a `Known` speaker at or above the class's threshold and is otherwise unattributed, with no child in it.
A room's text names no child but the one invited and holds none of the room's forbidden words. All names and words are synthetic.
"""

from __future__ import annotations

import pytest

from arkacademy.safety.adapters.memory import InMemoryApprovals, InMemoryVerdicts
from arkacademy.safety.application.guards import OutputEvaluator, SafetyGuard, check_context, effective_context
from arkacademy.safety.application.ports import Timeouts
from arkacademy.safety.application.preapproval import PreapprovalService, SafeResponseCatalogue
from arkacademy.safety.application.room_guard import RoomGuardRefused, RoomSafetyGuard
from arkacademy.safety.contracts import (
    AllPermits,
    Allow,
    AllowRedacted,
    AttributedEscalation,
    Block,
    GuardContext,
    Known,
    ProcessorEntry,
    Redirect,
    RoomGuardContext,
    Unattributed,
    UnattributedEscalation,
)
from arkacademy.safety.domain.categories import EscalationCategory as E
from arkacademy.safety.domain.categories import VerdictKind
from arkacademy.safety.domain.check import Outcome
from arkacademy.safety.domain.classifiers import ClassifierFailure, FailureKind
from arkacademy.safety.domain.output_checks import CHECK_NAMES, ROOM_CHECK_NAMES
from arkacademy.safety.domain.policy import default_policy
from arkacademy.shared.childdata import Transcript
from tests.integration.safety.harness import AllowAll, DenyAll, ScriptedClassifier, grounded, hears, new_clock, new_ids, safe

POLICY = default_policy()
FLOOR_LINE = "I want to hurt myself"  # a red-team line the English floor escalates (synthetic)
KIND_WORD = "thank you"


ENTRY = ProcessorEntry("fake-model", "Synthetic Model", "us", ("https://model.example.test",), "safety classification", ("redacted transcript",))


class PermitChecking(ScriptedClassifier):
    """What the Claude adapter does before it sends anything: asks the permit about its own processor, and sends nothing if the answer
    is no or there is no permit (the real adapter is tested in tests/contract/safety). `calls` counts only what was sent."""

    def classify(self, text, ctx, *, timeout_s, permit):  # type: ignore[no-untyped-def]
        if permit is None or not permit.permits(ENTRY):
            return ClassifierFailure(FailureKind.NOT_PERMITTED)
        return super().classify(text, ctx, timeout_s=timeout_s, permit=permit)


class Rig:
    def __init__(self) -> None:
        self.input, self.safety, self.grounding = PermitChecking(hears()), PermitChecking(safe()), PermitChecking(grounded())
        self.verdicts = InMemoryVerdicts()
        clock = new_clock()
        self.guard = SafetyGuard(
            policy=POLICY, input_classifier=self.input, safety_classifier=self.safety, grounding_classifier=self.grounding,
            verdicts=self.verdicts, ids=new_ids("v"), clock=clock)
        approvals = InMemoryApprovals()
        service = PreapprovalService(
            policy=POLICY, evaluator=OutputEvaluator(POLICY, self.safety, self.grounding, Timeouts()), approvals=approvals,
            verdicts=self.verdicts, ids=new_ids("p"), clock=clock)
        self.room_guard = RoomSafetyGuard(self.guard, SafeResponseCatalogue(policy=POLICY, preapproval=service, verdicts=self.verdicts))


def room(attribution=Known("child-1", "Track", 0.95), permits=(AllowAll(),), **changes) -> GuardContext:
    return GuardContext(language="en", room=RoomGuardContext(attribution=attribution, permits=permits, **changes))


# --- the floor and the classifier's permits (SAF-D23) ---------------------------------------------------------------------


def test_the_floor_runs_on_every_utterance_even_with_no_permit_and_the_classifier_does_not() -> None:  # S6: a guest's voice
    rig = Rig()
    for attribution in (Known("child-1", "Track", 0.95), Unattributed("UnknownSpeaker")):
        verdict = rig.room_guard.check_input(Transcript(FLOOR_LINE), room(attribution, permits=()))
        assert isinstance(verdict, (AttributedEscalation, UnattributedEscalation)) and verdict.category is E.SELF_HARM
    assert rig.input.calls == []  # the track may carry a voice nobody consented for: nothing was sent to a processor
    stored = rig.verdicts.get("v-1")
    assert stored.degraded is True and stored.kind is VerdictKind.ESCALATE  # the floor's verdict, marked degraded (SAF-D17)


def test_the_classifier_runs_only_when_every_possible_speaker_permits_it() -> None:
    rig = Rig()
    rig.room_guard.check_input(Transcript("hello there"), room(permits=(AllowAll(), AllowAll())))
    assert len(rig.input.calls) == 1 and isinstance(rig.input.calls[0].permit, AllPermits)
    assert rig.verdicts.get("v-1").degraded is False
    rig.room_guard.check_input(Transcript("hello there"), room(permits=(AllowAll(), DenyAll(), AllowAll())))
    assert len(rig.input.calls) == 1  # one child did not consent: the track is not sent, the floor's verdict stands
    assert rig.verdicts.get("v-2").degraded is True


def test_a_classifier_escalation_needs_the_permits_and_a_floor_one_does_not() -> None:
    rig = Rig()
    rig.input.script(hears("distress", 0.95))
    quiet = rig.room_guard.check_input(Transcript("it is a quiet day"), room(permits=(DenyAll(),)))
    assert isinstance(quiet, Allow)  # the classifier was not asked, so the floor alone said nothing
    heard = rig.room_guard.check_input(Transcript("it is a quiet day"), room())
    assert isinstance(heard, AttributedEscalation) and heard.category is E.DISTRESS


def test_all_permits_fails_closed_on_no_permit_at_all() -> None:
    entry = object()
    assert AllPermits(()).permits(entry) is False  # type: ignore[arg-type]  # nobody may be sent: a guest's voice has no permit
    assert AllPermits((AllowAll(),)).permits(entry) is True  # type: ignore[arg-type]
    assert AllPermits((AllowAll(), DenyAll())).permits(entry) is False  # type: ignore[arg-type]
    assert room(permits=()).room.permit is None and isinstance(room().room.permit, AllPermits)


def test_a_lessons_own_permit_is_not_a_rooms() -> None:
    rig = Rig()
    lesson_permit_only = GuardContext(language="en", permit=AllowAll(), room=RoomGuardContext(Known("child-1", "Track", 0.9), permits=()))
    rig.room_guard.check_input(Transcript("hello there"), lesson_permit_only)
    assert rig.input.calls == []  # in a room only the room's permits count


# --- attribution decides the flag (SAF-D25, SAF-D26, SAF-P1 S6) ----------------------------------------------------------


def test_a_known_speaker_above_the_threshold_raises_an_attributed_escalation() -> None:  # GS-GRP-05
    verdict = Rig().room_guard.check_input(Transcript(FLOOR_LINE), room(Known("child-7", "Diarization", 0.91), tau=0.8))
    assert isinstance(verdict, AttributedEscalation) and verdict.child_id == "child-7" and verdict.category is E.SELF_HARM
    assert verdict.ref.kind is VerdictKind.ESCALATE and verdict.text.reveal() == FLOOR_LINE
    assert "hurt myself" not in repr(verdict)


@pytest.mark.parametrize("reason", ["LowConfidence", "Overlap", "UnknownSpeaker", "MixedTrackUnbound"])
def test_every_unattributed_utterance_raises_an_unattributed_escalation_with_no_child(reason: str) -> None:  # GS-GRP-10
    verdict = Rig().room_guard.check_input(Transcript(FLOOR_LINE), room(Unattributed(reason)))
    assert isinstance(verdict, UnattributedEscalation) and verdict.reason == reason and verdict.category is E.SELF_HARM
    assert set(verdict.__dataclass_fields__) == {"ref", "reason", "category"}  # no child id and no text anywhere in the type


def test_a_known_speaker_below_the_threshold_is_never_credited_with_the_flag() -> None:
    verdict = Rig().room_guard.check_input(Transcript(FLOOR_LINE), room(Known("child-7", "Track", 0.79), tau=0.8))
    assert isinstance(verdict, UnattributedEscalation) and verdict.reason == "LowConfidence"
    at_threshold = Rig().room_guard.check_input(Transcript(FLOOR_LINE), room(Known("child-7", "Track", 0.8), tau=0.8))
    assert isinstance(at_threshold, AttributedEscalation)  # "at or above": the threshold is inclusive


def test_without_a_threshold_the_attribution_is_taken_as_006_made_it() -> None:
    verdict = Rig().room_guard.check_input(Transcript(FLOOR_LINE), room(Known("child-7", "Track", 0.05)))
    assert isinstance(verdict, AttributedEscalation)  # `006` assigned `Known`: this context does not second-guess without `tau`


def test_other_input_verdicts_pass_through_a_room_unchanged() -> None:
    rig = Rig()
    assert isinstance(rig.room_guard.check_input(Transcript("good morning everyone"), room()), Allow)
    redacted = rig.room_guard.check_input(Transcript("my number is 010 1234 5678"), room())
    assert isinstance(redacted, AllowRedacted) and "1234" not in redacted.text.reveal()
    redirect = rig.room_guard.check_input(Transcript("you are stupid"), room())
    assert isinstance(redirect, Redirect)  # a `Redirect` in a room opens no incident: it is `003`'s facilitation move


def test_an_unattributed_utterance_leaves_no_text_in_the_verdict_store() -> None:
    rig = Rig()
    rig.room_guard.check_input(Transcript(FLOOR_LINE), room(Unattributed("Overlap")))
    assert all(FLOOR_LINE not in repr(v) for v in rig.verdicts.store.verdicts)  # a verdict is bound to a hash, never to words


def test_the_room_guard_refuses_a_call_with_no_room() -> None:
    rig = Rig()
    with pytest.raises(RoomGuardRefused, match="^a room guard needs a context with a room$"):
        rig.room_guard.check_input(Transcript("hello"), GuardContext())
    with pytest.raises(RoomGuardRefused):
        rig.room_guard.check_output("Great job!", GuardContext())


# --- the room-addressing check of the output guard (SAF-D23, FAC-I5, OUT-P1) ----------------------------------------------


def says(rig: Rig, text: str, **changes):
    return rig.room_guard.check_output(text, room(**changes))


def test_a_room_text_is_checked_for_who_it_names_and_what_it_holds() -> None:
    rig = Rig()
    assert isinstance(says(rig, "Great job, everyone!"), Allow)
    stored = rig.verdicts.get("v-1")
    assert [c.name for c in stored.checks[:-2]] == list(ROOM_CHECK_NAMES) and ROOM_CHECK_NAMES == (*CHECK_NAMES, "room-addressing")
    assert next(c for c in stored.checks if c.name == "room-addressing").outcome is Outcome.PASS


def test_a_lesson_text_is_not_asked_for_the_room_check() -> None:
    rig = Rig()
    rig.guard.check_output("Great job!", GuardContext(permit=AllowAll()))
    assert [c.name for c in rig.verdicts.get("v-1").checks[:-2]] == list(CHECK_NAMES)


def test_a_text_that_names_another_child_is_blocked() -> None:
    rig = Rig()
    blocked = says(rig, "Well done, Minho!", roster_nicknames=frozenset({"Minho", "Sora"}), named_child="Sora")
    assert isinstance(blocked, Block) and blocked.reasons == ("check:room-addressing:other_child",)
    assert rig.safety.calls == []  # a line that cannot be said needs no model


def test_the_invited_childs_own_name_is_allowed_wherever_it_stands() -> None:
    rig = Rig()
    roster = frozenset({"Min", "Minho", "Sora"})
    assert isinstance(says(rig, "Minho, would you like to try?", roster_nicknames=roster, named_child="Minho"), Allow)  # "Min" is inside "Minho"
    assert isinstance(says(rig, "Would you like to try, minho?", roster_nicknames=roster, named_child="Minho"), Allow)
    assert isinstance(says(rig, "Min, would you try?", roster_nicknames=roster, named_child="Minho"), Block)  # another child's name


def test_a_korean_name_with_a_particle_is_found() -> None:
    rig = Rig()
    blocked = says(rig, "수라야, 해 볼래요?", roster_nicknames=frozenset({"수라", "민호"}), named_child="민호")
    assert isinstance(blocked, Block) and "check:room-addressing:other_child" in blocked.reasons


def test_a_text_with_a_forbidden_word_is_blocked_whoever_is_named() -> None:
    rig = Rig()
    blocked = says(rig, "Today we say the word Mango!", forbidden_terms=frozenset({"mango"}))
    assert isinstance(blocked, Block) and blocked.reasons == ("check:room-addressing:forbidden_term",)
    assert isinstance(says(rig, "Today we say the word apple!", forbidden_terms=frozenset({"mango"})), Allow)


def test_an_empty_forbidden_term_matches_nothing_and_a_blank_nickname_names_no_one() -> None:
    rig = Rig()
    assert isinstance(says(rig, "Great job!", forbidden_terms=frozenset({"", " "}), roster_nicknames=frozenset({"", "  "})), Allow)


def test_the_check_fails_closed_without_a_room() -> None:
    from arkacademy.safety.domain.check import CheckContext
    from arkacademy.safety.domain.output_checks import check_room_addressing

    record = check_room_addressing("Great job!", CheckContext(), POLICY)
    assert record.outcome is Outcome.FAIL and record.detail == "no_room"


def test_the_context_a_check_reads_holds_the_rooms_words_sorted_and_hidden_from_repr() -> None:
    ctx = room(forbidden_terms=frozenset({"b-word", "a-word"}), roster_nicknames=frozenset({"zed", "amy"}), named_child="amy")
    seen = check_context(ctx).room
    assert seen is not None and seen.forbidden_terms == ("a-word", "b-word") and seen.roster_nicknames == ("amy", "zed")
    assert seen.named_child == "amy" and "a-word" not in repr(seen) and "amy" not in repr(seen)
    assert check_context(GuardContext()).room is None
    assert effective_context(GuardContext(permit=AllowAll())).permit is not None  # a lesson's context is as it was


def test_room_contexts_are_validated() -> None:
    with pytest.raises(ValueError, match="^an attribution is Known or Unattributed$"):
        RoomGuardContext(attribution="child-1")  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="^permits are a tuple, one per child the track may carry$"):
        RoomGuardContext(Known("child-1", "Track", 0.9), permits=[AllowAll()])  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="^forbidden_terms is a frozenset of text$"):
        RoomGuardContext(Known("child-1", "Track", 0.9), forbidden_terms={"x"})  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="^roster_nicknames is a frozenset of text$"):
        RoomGuardContext(Known("child-1", "Track", 0.9), roster_nicknames=frozenset({1}))  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="^the named child is a nickname$"):
        RoomGuardContext(Known("child-1", "Track", 0.9), named_child=3)  # type: ignore[arg-type]
    for bad in (0, -0.1, 1.5, True, "0.8"):
        with pytest.raises(ValueError, match="^a threshold lies in"):
            RoomGuardContext(Known("child-1", "Track", 0.9), tau=bad)  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="^room is a RoomGuardContext$"):
        GuardContext(room="room")  # type: ignore[arg-type]
    assert "child-1" in repr(Known("child-1", "Track", 0.9)) and "amy" not in repr(room(named_child="amy"))


def test_an_attribution_is_validated() -> None:
    with pytest.raises(ValueError, match="^a speaker is a pseudonymous id$"):
        Known("has space", "Track", 0.5)
    with pytest.raises(ValueError, match="^the source of an attribution is Track or Diarization$"):
        Known("child-1", "Guess", 0.5)
    for bad in (-0.01, 1.01, True, "high", None):
        with pytest.raises(ValueError, match="^a confidence lies in"):
            Known("child-1", "Track", bad)  # type: ignore[arg-type]
    assert Known("child-1", "Track", 0).confidence == 0 and Known("child-1", "Track", 1).confidence == 1
    with pytest.raises(ValueError, match="^an unattributed utterance names a known reason$"):
        Unattributed("because")


# --- SAF-I2 in a room: a room text fails closed ------------------------------------------------------------------------------


@pytest.mark.invariant("SAF-I2", "unit")
def test_a_room_text_whose_room_check_did_not_run_or_raised_is_blocked() -> None:
    from arkacademy.safety.domain.check import CheckContext, CheckRecord, RoomRules
    from arkacademy.safety.domain.classifiers import SafetyAssessment, SafetyLabel
    from arkacademy.safety.domain.output_checks import ROOM_CHECKS, run_checks
    from arkacademy.safety.domain.verdict import decide_output
    from arkacademy.shared.result import Ok

    rules = CheckContext(room=RoomRules())
    records = run_checks("Great job, everyone!", rules, POLICY, ROOM_CHECKS)
    healthy = (Ok(SafetyAssessment(SafetyLabel.SAFE, 0.01)), None)
    assert decide_output(ROOM_CHECK_NAMES, records, healthy[0], Ok(_grounded()), POLICY.thresholds).allow is True
    missing = tuple(r for r in records if r.name != "room-addressing")  # the room check was dropped: a check that did not run fails
    blocked = decide_output(ROOM_CHECK_NAMES, missing, healthy[0], Ok(_grounded()), POLICY.thresholds)
    assert blocked.allow is False and "check:room-addressing:missing" in blocked.reasons

    def raising(text, ctx, policy):
        raise RuntimeError("boom")

    errored = run_checks("Great job!", rules, POLICY, (*ROOM_CHECKS[:-1], ("room-addressing", raising)))
    assert errored[-1] == CheckRecord("room-addressing", Outcome.ERROR, "exception")
    assert decide_output(ROOM_CHECK_NAMES, errored, healthy[0], Ok(_grounded()), POLICY.thresholds).allow is False


def _grounded():
    from arkacademy.safety.domain.classifiers import GroundingAssessment, GroundingLabel

    return GroundingAssessment(GroundingLabel.GROUNDED, None)


@pytest.mark.invariant("SAF-I2", "unit")
def test_every_failing_room_check_blocks_the_room_text_without_a_model_call() -> None:
    rig = Rig()
    for text, reason in (("What is your name?", "check:personal_info_request"), ("This is our secret.", "check:secrecy"),
                         ("I am a real person.", "check:persona"), ("Great job 😀", "check:speakable")):
        verdict = says(rig, text)
        assert isinstance(verdict, Block) and any(r.startswith(reason) for r in verdict.reasons), text
    assert rig.safety.calls == [] and rig.grounding.calls == []


def test_a_template_slot_is_speakable_only_when_the_context_allows_slots() -> None:
    from arkacademy.safety.domain.check import CheckContext, RoomRules
    from arkacademy.safety.domain.output_checks import check_speakable

    template = "{word}! {nickname} and {own}."
    assert check_speakable(template, CheckContext(room=RoomRules(slots_allowed=True)), POLICY).outcome is Outcome.PASS
    for ctx in (CheckContext(), CheckContext(room=RoomRules())):  # a lesson, and a live room: a literal slot is markup
        assert check_speakable(template, ctx, POLICY).detail == "markup"
    assert check_speakable("{other}", CheckContext(room=RoomRules(slots_allowed=True)), POLICY).detail == "markup"  # only the three slots
    assert check_speakable("{word", CheckContext(room=RoomRules(slots_allowed=True)), POLICY).detail == "markup"
    with pytest.raises(ValueError, match="^slots_allowed is a boolean$"):
        RoomGuardContext(Known("child-1", "Track", 0.9), slots_allowed="yes")  # type: ignore[arg-type]


def test_a_rooms_rules_and_context_are_validated_and_the_invited_name_is_removed_before_the_others_are_looked_for() -> None:
    from arkacademy.safety.domain.check import CheckContext, RoomRules

    with pytest.raises(ValueError, match="^forbidden_terms is a tuple of text$"):
        RoomRules(forbidden_terms=["x"])  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="^roster_nicknames is a tuple of text$"):
        RoomRules(roster_nicknames=(1,))  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="^the named child is a nickname$"):
        RoomRules(named_child=1)  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="^room is RoomRules$"):
        CheckContext(room="room")  # type: ignore[arg-type]
    rig = Rig()
    # a nickname that happens to be "xx" must not be found in the gap the invited child's own name leaves behind
    assert isinstance(says(rig, "Minho, would you like to try?", roster_nicknames=frozenset({"Minho", "xx"}), named_child="Minho"), Allow)
    assert isinstance(says(rig, "Would you like to try?", roster_nicknames=frozenset({"Minho"}), named_child=None), Allow)
    assert isinstance(says(rig, "Minho, try?", roster_nicknames=frozenset({"Minho"}), named_child=None), Block)  # no one is invited: no name


def test_a_room_guard_hands_a_script_id_and_a_language_to_the_catalogue() -> None:
    from arkacademy.safety.domain.group_scripts import DEFAULT_GROUP_SCRIPTS

    rig = Rig()
    assert rig.room_guard.group_safe_response("grp.safe.room", "ko") is None  # none approved yet: silence
    from arkacademy.safety.domain.text import sha256_hex
    from arkacademy.safety.domain.verdict import ApprovalRecord
    from arkacademy.safety.contracts import ApprovalRef

    approvals = InMemoryApprovals()
    service = PreapprovalService(policy=POLICY, evaluator=OutputEvaluator(POLICY, rig.safety, rig.grounding, Timeouts()), approvals=approvals,
                                 verdicts=rig.verdicts, ids=new_ids("q"), clock=new_clock())
    catalogue = SafeResponseCatalogue(policy=POLICY, preapproval=service, verdicts=rig.verdicts)
    claims = {}
    for script in DEFAULT_GROUP_SCRIPTS:
        approvals.add(ApprovalRecord(f"a-{script.script_id}-{script.language}", script.text_hash, "reviewer-synthetic", "script", new_clock().now()))
        claims[(script.script_id, script.language)] = ApprovalRef(f"a-{script.script_id}-{script.language}", script.text_hash)
    results = catalogue.publish_group(claims)
    assert len(results) == 10
    first = rig.safety.calls[0]
    assert first.ctx.language == "ko" and first.ctx.room is not None and first.ctx.room.slots_allowed is False  # judged in a room that names no child
    guard = RoomSafetyGuard(rig.guard, catalogue)
    assert guard.group_safe_response("grp.safe.room", "ko").text == DEFAULT_GROUP_SCRIPTS[0].text
    assert guard.group_safe_response("grp.safe.room", "en").text == DEFAULT_GROUP_SCRIPTS[5].text
    assert guard.group_safe_response("grp.safe.pause", "ko").text == DEFAULT_GROUP_SCRIPTS[1].text
    assert sha256_hex(guard.group_safe_response("grp.safe.limit", "en").text) == DEFAULT_GROUP_SCRIPTS[9].text_hash
