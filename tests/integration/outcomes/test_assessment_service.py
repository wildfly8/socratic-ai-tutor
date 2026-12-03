"""OUT-I2 and OUT-I4 through the application layer: a whole assessment from `003`'s assets to its scores, and the delayed test's spacing on the
exposure index of its own transaction (specs/008-outcomes invariants.md, Integration). In-memory store and the fakes of the neighbours."""

from __future__ import annotations

import asyncio
from dataclasses import replace
from datetime import timedelta

import pytest

from socratic_ai_tutor.curriculum.contracts import UnknownItem
from socratic_ai_tutor.outcomes.application.assessment_service import RECEPTIVE_PROMPT, build_items
from socratic_ai_tutor.outcomes.domain import assessment as A
from socratic_ai_tutor.outcomes.domain import protocol as P
from socratic_ai_tutor.outcomes.domain.exposure import SessionFact
from socratic_ai_tutor.outcomes.domain.schedule import AssessmentKind
from socratic_ai_tutor.shared.childdata import RedactedText
from socratic_ai_tutor.shared.result import Rejection
from tests.integration.outcomes.fakes import Lesson, lexeme_of, published_item
from tests.integration.outcomes.harness import DELAYED_DAY, PRE_DAY, World, child, delayed_ready, ready, run, sit
from tests.property.outcomes import oracles
from tests.property.outcomes.strategies import at


@pytest.mark.invariant("OUT-I2", "integration")
def test_an_assessment_through_the_service_records_every_item_and_scores_it() -> None:
    async def scenario() -> None:
        world = World()
        await ready(world)
        world.go_to(PRE_DAY)
        ended = await sit(world, child(1), AssessmentKind.PRE, answers=lambda item: "right")
        assert ended.status is A.Status.ENDED and len(ended.responses) == len(ended.items) == 18 and oracles.j2(ended)
        assert [r.index for r in ended.responses] == list(range(18)) and all(m.text in A.ACKS for m in ended.moves if isinstance(m, A.Acknowledged))
        assert [s.correct for s in ended.scores()] == [True] * 18
        # every word the tutor said was a prompt or one of the neutral acknowledgements (a test that gives no feedback)
        said = [m.text for m in ended.moves if isinstance(m, (A.Prompted, A.Repeated, A.Acknowledged))]
        assert set(said) <= {item.prompt for item in ended.items} | set(A.ACKS)
        # the store keeps the log from which the session is rebuilt
        stream = f"assessment:{child(1)}:{ended.session_id}"
        assert A.fold(world.store.peek(stream)) == ended

    run(scenario())


@pytest.mark.invariant("OUT-I2", "integration")
def test_the_tutor_says_the_same_to_a_child_who_is_right_wrong_or_silent() -> None:
    """The same child, in three worlds that differ only in how they answer: every word the tutor says is identical."""
    async def spoken(how: str) -> list[tuple[str, str | None]]:
        world = World()
        await ready(world)
        world.go_to(PRE_DAY)
        session = await sit(world, child(1), AssessmentKind.PRE, answers=lambda item: how)
        return [(type(m).__name__, getattr(m, "text", None)) for m in session.moves]

    right, wrong, silent = run(spoken("right")), run(spoken("wrong")), run(spoken("silence"))
    assert right == wrong == silent
    assert [text for name, text in right if name == "Acknowledged"] == [A.ack_text(i) for i in range(18)]


@pytest.mark.invariant("OUT-I2", "integration")
def test_the_items_are_in_the_locked_order_of_the_child_and_the_test() -> None:
    async def scenario() -> None:
        world = World()
        await ready(world)
        world.go_to(PRE_DAY)
        first = await world.assessment.begin(child(1), AssessmentKind.PRE)
        second = await world.assessment.begin(child(2), AssessmentKind.PRE)
        assert isinstance(first, A.AssessmentSession) and isinstance(second, A.AssessmentSession)
        assert sorted(first.items, key=repr) == sorted(second.items, key=repr)  # the same probes for every child
        assert first.items != second.items  # in an order that is each child's own
        locked = (await world.protocol.current()).locked_hash
        assert first.items == A.order_items(first.items, locked, 1, AssessmentKind.PRE)
        # a child who stops can sit the test again, in the same order
        await world.assessment.withdraw(child(1), first.session_id)
        again = await world.assessment.begin(child(1), AssessmentKind.PRE)
        assert again.items == first.items and again.session_id != first.session_id

    run(scenario())


@pytest.mark.invariant("OUT-I2", "integration")
def test_an_expressive_answer_is_graded_by_the_matcher_and_a_doubtful_one_is_not_learned() -> None:
    async def scenario() -> None:
        world = World()
        await ready(world)
        world.go_to(PRE_DAY)
        session = await world.assessment.begin(child(1), AssessmentKind.PRE)
        by_kind = {}
        for item in session.items:
            if item.item_type is A.ItemType.EXPRESSIVE and "exact" not in by_kind:
                by_kind["exact"] = item
        grades = []
        for item in session.items:
            world.clock.advance(5)
            await world.assessment.prompt(child(1), session.session_id)
            if item.item_type is A.ItemType.EXPRESSIVE:
                said = [lexeme_of(item.word.item_id), f"a {lexeme_of(item.word.item_id)} maybe", "nothing like it"][len(grades) % 3]
                grades.append(said)
                await world.assessment.respond(child(1), session.session_id, transcript=RedactedText(said))
            else:
                await world.assessment.respond(child(1), session.session_id, outcome=A.Outcome.REFUSED)
        ended = await world.assessment.end(child(1), session.session_id)
        scored = [s for s in ended.scores() if s.item_type is A.ItemType.EXPRESSIVE]
        assert [(s.correct, s.needs_review) for s in scored] == [(True, False), (False, True), (False, False)] * 2
        assert not any(s.correct for s in ended.scores() if s.item_type is A.ItemType.RECEPTIVE)  # refused is wrong

    run(scenario())


@pytest.mark.invariant("OUT-I2", "integration")
def test_the_assessment_is_refused_without_a_locked_protocol_an_enrollment_the_day_or_its_assets() -> None:
    async def scenario() -> None:
        world = World()
        assert await world.assessment.begin(child(1), AssessmentKind.PRE) == Rejection(
            "protocol_not_locked", "an assessment is given under the locked protocol")
        await ready(world)
        world.go_to(PRE_DAY)
        assert await world.assessment.begin(child(9), AssessmentKind.PRE) == Rejection(
            "not_enrolled", "only an active child of the pilot is assessed")
        assert (await world.assessment.begin("not an id", AssessmentKind.PRE)).code == "invalid_request"
        assert await world.assessment.begin(child(1), AssessmentKind.POST) == Rejection("outside_schedule", "this test is not given today")
        first = await world.assessment.begin(child(1), AssessmentKind.PRE)
        assert await world.assessment.begin(child(1), AssessmentKind.PRE) == Rejection("session_running", "a session of this test is open")
        await sit_rest(world, first)
        assert await world.assessment.begin(child(1), AssessmentKind.PRE) == Rejection("already_assessed", "the child has this test already")
        world.go_to(at(days=8))  # 2027-01-19: teaching has started and the pre-test window is over
        assert await world.assessment.begin(child(2), AssessmentKind.PRE) == Rejection("outside_schedule", "this test is not given today")
        world.go_to(DELAYED_DAY)
        assert await world.assessment.begin(child(1), AssessmentKind.DELAYED) == Rejection(
            "window_not_open", "the delayed test is given in the delay window")

    run(scenario())


@pytest.mark.invariant("OUT-I2", "integration")
def test_a_closed_protocol_gives_no_assessment_even_on_the_days_that_the_schedule_names() -> None:
    """`Close` ends the protocol and releases the confinement (OUT-Q14: it is not a pause): the pre-test of an active child on its day is refused as
    one without a lock is, because an assessment is given under the locked protocol."""
    async def scenario() -> None:
        world = World()
        await ready(world)
        world.go_to(PRE_DAY)
        assert (await world.protocol.close()).status is P.Status.CLOSED
        assert await world.assessment.begin(child(1), AssessmentKind.PRE) == Rejection(
            "protocol_not_locked", "an assessment is given under the locked protocol")

    run(scenario())


async def sit_rest(world: World, session: A.AssessmentSession) -> None:
    for _ in session.items:
        world.clock.advance(5)
        await world.assessment.prompt(session.child_id, session.session_id)
        await world.assessment.respond(session.child_id, session.session_id, outcome=A.Outcome.NO_RESPONSE)
    await world.assessment.end(session.child_id, session.session_id)


@pytest.mark.invariant("OUT-I2", "integration")
def test_a_child_who_stops_withdraws_the_session_and_nothing_is_scored() -> None:
    async def scenario() -> None:
        world = World()
        await ready(world)
        world.go_to(PRE_DAY)
        session = await world.assessment.begin(child(1), AssessmentKind.PRE)
        await world.assessment.prompt(child(1), session.session_id)
        repeated = await world.assessment.repeat(child(1), session.session_id)
        assert isinstance(repeated, A.Repeated) and repeated.text == session.items[0].prompt
        assert (await world.assessment.repeat(child(1), session.session_id)).code == "repeat_used"
        withdrawn = await world.assessment.withdraw(child(1), session.session_id)
        assert withdrawn.status is A.Status.WITHDRAWN and withdrawn.scores() == ()
        assert (await world.assessment.prompt(child(1), session.session_id)).code == "session_over"
        assert (await world.assessment.respond(child(1), session.session_id, outcome=A.Outcome.REFUSED)).code == "no_open_prompt"
        assert (await world.assessment.end(child(1), session.session_id)).code == "session_over"
        assert (await world.assessment.prompt(child(1), "id-missing")).code == "no_such_session"
        assert (await world.assessment.withdraw("not an id", "x")).code == "invalid_request"

    run(scenario())


@pytest.mark.invariant("OUT-I2", "integration")
def test_the_assets_that_are_not_what_the_protocol_pinned_are_refused_with_a_typed_failure() -> None:
    async def scenario() -> None:
        world = World()
        await ready(world)
        world.go_to(PRE_DAY)
        world.assets.usage = "teaching"
        assert await world.assessment.begin(child(1), AssessmentKind.PRE) == Rejection(
            "lesson_pictures_in_assessment", "an assessment uses assessment pictures only")
        world.assets.usage = "assessment"
        world.assets.describe = False
        assert await world.assessment.begin(child(1), AssessmentKind.PRE) == Rejection(
            "assets_incomplete", "an assessed word lacks its expressive description")
        world.assets.describe = True
        world.assets.version_shift = 1
        assert await world.assessment.begin(child(1), AssessmentKind.PRE) == Rejection(
            "assets_version_mismatch", "the assets are not those of the version the protocol pinned")
        world.assets.version_shift = 0
        world.assets.sets_per_word = 1  # `003` publishes one set for each word: the protocol's two are not there (OUT-D29, OUT-Q13)
        assert await world.assessment.begin(child(1), AssessmentKind.PRE) == Rejection(
            "assets_incomplete", "an assessed word lacks its published item or its picture sets")

    run(scenario())


@pytest.mark.invariant("OUT-I2", "integration")
def test_a_version_of_an_assessed_word_published_after_the_pinned_one_is_ignored_and_one_that_replaces_it_is_refused() -> None:
    """`003`'s reader returns an entry for every published version of an item, so a word that has a newer version has entries of two versions: the
    items are made from the pinned version's, and the pinned version missing while another is there is a mismatch, not an assessment of the other."""
    async def scenario() -> None:
        world = World()
        await ready(world)
        world.go_to(PRE_DAY)
        plain = await world.assessment.begin(child(1), AssessmentKind.PRE)
        world.assets.newer_versions = 2
        newer = await world.assessment.begin(child(2), AssessmentKind.PRE)
        assert isinstance(newer, A.AssessmentSession)
        pinned_pictures = {asset_id for item in plain.items for asset_id in item.choices}
        assert {asset_id for item in newer.items for asset_id in item.choices} == pinned_pictures  # no picture of a later version is used
        assert len(newer.items) == len(plain.items) == 18 and {i.word.version for i in newer.items} == {1}
        await world.assessment.withdraw(child(1), plain.session_id)  # the child stops, and may sit the test again
        world.assets.version_shift = 1  # now the pinned version 1 is not published, and versions 2 to 4 are
        assert await world.assessment.begin(child(1), AssessmentKind.PRE) == Rejection(
            "assets_version_mismatch", "the assets are not those of the version the protocol pinned")

    run(scenario())


@pytest.mark.invariant("OUT-I2", "integration")
def test_an_assessed_word_that_is_not_published_or_a_description_that_says_its_word_refuses_the_session_before_it_begins() -> None:
    async def scenario() -> None:
        world = World()
        await ready(world)
        world.go_to(PRE_DAY)
        published, described = world.assets.items, world.assets.assessment_assets

        def unknown(refs):
            raise UnknownItem(refs[0].item_id)

        world.assets.items = unknown
        assert await world.assessment.begin(child(1), AssessmentKind.PRE) == Rejection("assets_incomplete", "an assessed word is not published")
        world.assets.items = published

        def leaking(word_set):  # `003`'s description of a word that says the word: the expressive prompt would give the answer away
            return [replace(e, prompt=f"It is the {lexeme_of(e.item_ref.item_id)}.") if e.prompt is not None else e for e in described(word_set)]

        world.assets.assessment_assets = leaking
        assert await world.assessment.begin(child(1), AssessmentKind.PRE) == Rejection(
            "expressive_prompt_leaks", "an expressive prompt says its own target word")
        assert not [name for name in world.store.logs if name.startswith("assessment:")]  # a refusal writes nothing
        world.assets.assessment_assets = described
        assert isinstance(await world.assessment.begin(child(1), AssessmentKind.PRE), A.AssessmentSession)

    run(scenario())


@pytest.mark.invariant("OUT-I2", "integration")
def test_a_call_for_a_malformed_child_or_a_session_that_has_not_begun_is_a_typed_refusal() -> None:
    async def scenario() -> None:
        world = World()
        await ready(world)
        world.go_to(PRE_DAY)
        calls = {
            "prompt": lambda who, session: world.assessment.prompt(who, session),
            "repeat": lambda who, session: world.assessment.repeat(who, session),
            "respond": lambda who, session: world.assessment.respond(who, session, outcome=A.Outcome.REFUSED),
            "end": lambda who, session: world.assessment.end(who, session),
            "withdraw": lambda who, session: world.assessment.withdraw(who, session),
        }
        for name, call in calls.items():
            assert await call("not an id", "id-1") == Rejection("invalid_request", "the request is malformed"), name
            for session_id in ("id-missing", "not a session id"):  # a session is looked up by name, and no such name was ever begun
                assert await call(child(1), session_id) == Rejection("no_such_session", "the session has not begun"), (name, session_id)
        assert not [name for name in world.store.logs if name.startswith("assessment:")]

    run(scenario())


@pytest.mark.invariant("OUT-I2", "integration")
def test_a_response_before_the_prompt_or_one_the_item_cannot_have_is_refused_and_writes_nothing() -> None:
    async def scenario() -> None:
        world = World()
        await ready(world)
        world.go_to(PRE_DAY)
        session = await world.assessment.begin(child(1), AssessmentKind.PRE)
        stream = f"assessment:{child(1)}:{session.session_id}"
        no_prompt = Rejection("no_open_prompt", "a response answers the item being asked")
        assert await world.assessment.respond(child(1), session.session_id, outcome=A.Outcome.REFUSED) == no_prompt  # nothing was asked yet
        await world.assessment.prompt(child(1), session.session_id)
        written = len(world.store.peek(stream))
        item = session.items[0]
        impossible = [{"choice_id": "not-one-of-the-four"}, {"transcript": RedactedText("a word")}, {}] if item.item_type is A.ItemType.RECEPTIVE \
            else [{"choice_id": item.word.item_id}, {}]
        for response in impossible:  # a picture the item does not offer, words for a picture item, an answer that is none
            assert await world.assessment.respond(child(1), session.session_id, **response) == Rejection(
                "response_does_not_fit", "the response is not one this item can have"), response
        assert len(world.store.peek(stream)) == written  # none of them was kept
        assert isinstance(await world.assessment.respond(child(1), session.session_id, outcome=A.Outcome.NO_RESPONSE), A.Acknowledged)

    run(scenario())


def test_the_items_are_built_from_the_locked_words_two_receptive_sets_and_one_description_each() -> None:
    world = World()
    entries = [*world.assets.assessment_assets("A"), *world.assets.assessment_assets("B")]
    published = {w.item_id: published_item(w.item_id, w.version) for w in world.content.word_sets.assessed()}
    items = build_items(world.content, entries, published)
    assert len(items) == 18 and [i.item_type for i in items].count(A.ItemType.RECEPTIVE) == 12
    first = items[0]
    assert first.prompt == RECEPTIVE_PROMPT.format(word=lexeme_of(first.word.item_id)) and len(first.choices) == 4
    assert all(i.leak_spec is not None for i in items if i.item_type is A.ItemType.EXPRESSIVE)
    assert {i.word.item_id for i in items} == {w.item_id for w in world.content.word_sets.assessed()}
    short = build_items(world.content, entries[:-1], published)
    assert short == Rejection("assets_incomplete", "an assessed word lacks its published item or its picture sets")
    wrong_set = [*world.assets.assessment_assets("B"), *world.assets.assessment_assets("A")]
    wrong_set = [type(e)(e.item_ref, "A" if e.word_set == "B" else "B", e.choices, e.target_id, e.prompt) for e in wrong_set]
    assert build_items(world.content, wrong_set, published) == Rejection("assets_wrong_set", "an asset belongs to another word set than the protocol's")


INCOMPLETE = Rejection("assets_incomplete", "an assessed word lacks its published item or its picture sets")
MISMATCH = Rejection("assets_version_mismatch", "the assets are not those of the version the protocol pinned")


def build_with(world: World, *, entries=None, published=None):
    """`build_items` over `003`'s entries and published items as the fake gives them, unless a test hands it others."""
    given = entries if entries is not None else [*world.assets.assessment_assets("A"), *world.assets.assessment_assets("B")]
    known = published if published is not None else {w.item_id: published_item(w.item_id, w.version) for w in world.content.word_sets.assessed()}
    return build_items(world.content, given, known)


def test_every_way_in_which_the_assets_of_a_word_are_not_what_the_protocol_pinned_is_its_own_typed_refusal_with_its_own_words() -> None:
    world = World()
    first = world.content.word_sets.a[0]  # the first word `build_items` meets
    entries = [*world.assets.assessment_assets("A"), *world.assets.assessment_assets("B")]
    published = {w.item_id: published_item(w.item_id, w.version) for w in world.content.word_sets.assessed()}
    assert len(build_with(world)) == 18
    # the word is not published, though entries for it are given
    assert build_with(world, published={k: v for k, v in published.items() if k != first.item_id}) == INCOMPLETE
    # the word has no entries at all, though it is published
    assert build_with(world, entries=[e for e in entries if e.item_ref.item_id != first.item_id]) == INCOMPLETE
    # entries of other versions only: the pinned version is not there
    shifted = [replace(e, item_ref=replace(e.item_ref, version=2)) if e.item_ref.item_id == first.item_id else e for e in entries]
    assert build_with(world, entries=shifted) == MISMATCH
    # the published item is of another version than the one pinned
    assert build_with(world, published={**published, first.item_id: published_item(first.item_id, 2)}) == MISMATCH
    # fewer sets than the protocol asks for: one entry of the pinned version where two are needed
    once = [e for e in entries if not (e.item_ref.item_id == first.item_id and e.prompt is None)]
    assert build_with(world, entries=once) == INCOMPLETE
    # a description is missing: the entries are there, none of them describes the word
    undescribed = [replace(e, prompt=None) if e.item_ref.item_id == first.item_id else e for e in entries]
    assert build_with(world, entries=undescribed) == Rejection("assets_incomplete", "an assessed word lacks its expressive description")
    # the word's entries belong to the other set
    other_set = [replace(e, word_set="B") if e.item_ref.item_id == first.item_id else e for e in entries]
    assert build_with(world, entries=other_set) == Rejection("assets_wrong_set", "an asset belongs to another word set than the protocol's")
    # a lesson picture among the four
    lesson_picture = [replace(e, choices=(replace(e.choices[0], usage="teaching"), *e.choices[1:])) if e.item_ref.item_id == first.item_id else e
                      for e in entries]
    assert build_with(world, entries=lesson_picture) == Rejection("lesson_pictures_in_assessment", "an assessment uses assessment pictures only")


def test_more_sets_than_the_protocol_asks_for_are_not_used_and_the_description_is_taken_from_the_pinned_version() -> None:
    world = World()
    world.assets.sets_per_word = 3
    items = build_with(world)
    assert len(items) == 18  # two receptive sets and a description for each of the six words, whatever else `003` gives
    word = world.content.word_sets.a[0].item_id
    receptive = [i for i in items if i.word.item_id == word and i.item_type is A.ItemType.RECEPTIVE]
    assert [i.choices for i in receptive] == [tuple(f"{word}-s{n}-p{k}" for k in range(4)) for n in (0, 1)]  # the first two, in the order given
    described = [i for i in items if i.word.item_id == word and i.item_type is A.ItemType.EXPRESSIVE]
    assert len(described) == 1 and described[0].prompt.endswith("Describe 0.") and described[0].leak_spec.lexeme == lexeme_of(word)
    assert all(i.target_id == i.choices[1] for i in receptive)  # the target of each set is the picture `003` named


# --- the delayed test and OUT-I4 ----------------------------------------------------------------------------------------------


@pytest.mark.invariant("OUT-I4", "integration")
def test_the_delayed_test_runs_on_an_index_with_no_lesson_in_its_window_and_completes_the_enrollment() -> None:
    async def scenario() -> None:
        world = World()
        session = await delayed_ready(world)
        for index, _item in enumerate(session.items):
            world.clock.advance(10)
            prompted = await world.assessment.prompt(child(1), session.session_id)
            assert isinstance(prompted, A.Prompted) and prompted.index == index
            await world.assessment.respond(child(1), session.session_id, outcome=A.Outcome.NO_RESPONSE)
        ended = await world.assessment.end(child(1), session.session_id)
        assert ended.status is A.Status.ENDED and oracles.j4(ended, [])
        enrollment = (await world.register()).of(child(1))
        assert enrollment.status.value == "Completed" and await world.held_out.held_out(child(1)) == frozenset()  # released only afterwards

    run(scenario())


@pytest.mark.invariant("OUT-I4", "integration")
def test_the_delayed_test_of_a_family_that_withdrew_meanwhile_neither_ends_nor_completes_the_enrollment() -> None:
    """All or nothing: the delayed test ends in the same transaction that completes the enrollment, and a withdrawn enrollment does not complete."""
    async def scenario() -> None:
        world = World()
        session = await delayed_ready(world)
        for _ in session.items:
            world.clock.advance(10)
            await world.assessment.prompt(child(1), session.session_id)
            await world.assessment.respond(child(1), session.session_id, outcome=A.Outcome.NO_RESPONSE)
        await world.enrollment.withdraw(child(1), "guardian")
        assert await world.assessment.end(child(1), session.session_id) == Rejection("withdrawn", "the child withdrew")
        kept = A.fold(world.store.peek(f"assessment:{child(1)}:{session.session_id}"))
        assert kept.status is A.Status.RUNNING and len(kept.responses) == len(kept.items)  # it stays as it was: running, fully answered
        assert (await world.register()).of(child(1)).status.value == "Withdrawn"
        assert (await world.assessment.withdraw(child(1), session.session_id)).status is A.Status.WITHDRAWN  # the child can still stop it

    run(scenario())


@pytest.mark.invariant("OUT-I4", "integration")
def test_a_lesson_that_the_ledger_has_not_heard_of_still_postpones_the_item() -> None:
    """S3: the administration reads `001`'s own session index in its transaction, so a ledger that lags (here it is empty) hides nothing."""
    async def scenario() -> None:
        world = World()
        session = await delayed_ready(world)
        word = session.items[0].word.item_id
        now = world.clock.now()
        for closed_days_ago, due in ((6, False), (7, True)):
            world.tutoring.lessons[f"lesson-x{closed_days_ago}"] = Lesson(child(1), SessionFact(
                f"lesson-x{closed_days_ago}", frozenset({word}), frozenset(), now - timedelta(days=9), now - timedelta(days=closed_days_ago)), (word,))
            attempt = await world.assessment.prompt(child(1), session.session_id)
            assert isinstance(attempt, A.Prompted) is due, (closed_days_ago, attempt)
            if due:
                break
            del world.tutoring.lessons[f"lesson-x{closed_days_ago}"]
        assert (await world.assessment.prompt(child(1), session.session_id)).code == "prompt_not_due"  # the item that was given is answered first

    run(scenario())


@pytest.mark.invariant("OUT-I4", "integration")
def test_a_paused_lesson_that_has_the_word_postpones_the_item_however_long_it_has_been_paused() -> None:
    async def scenario() -> None:
        world = World()
        session = await delayed_ready(world)
        word = session.items[0].word.item_id
        now = world.clock.now()
        world.tutoring.lessons["lesson-paused"] = Lesson(child(1), SessionFact("lesson-paused", frozenset({word}), frozenset(), now - timedelta(days=30)), (word,))
        refusal = await world.assessment.prompt(child(1), session.session_id)
        assert refusal == Rejection("delayed_item_too_soon", "the word was exposed less than seven days ago")
        world.tutoring.close("lesson-paused")  # it resumes, finishes, and closes now: still not seven days
        assert (await world.assessment.prompt(child(1), session.session_id)).code == "delayed_item_too_soon"
        world.clock.advance(7 * 86400)
        assert isinstance(await world.assessment.prompt(child(1), session.session_id), A.Prompted)

    run(scenario())


@pytest.mark.invariant("OUT-I4", "integration")
def test_an_administration_and_a_lesson_start_for_the_same_learner_do_not_interleave() -> None:
    """The administration holds the child's lock exclusively from its read of the index to its commit; a lesson's start, which reads the
    held-out set under the lock shared, waits for it, so no lesson can start between the read and the commit."""
    async def scenario() -> None:
        world = World()
        session = await delayed_ready(world)
        order: list[str] = []
        original = world.tutoring.sessions

        async def slow_sessions(tx, child_id, since):
            found = await original(tx, child_id, since)
            order.append("administration read the index")
            await asyncio.sleep(0.05)  # a lesson tries to start meanwhile
            return found

        world.tutoring.sessions = slow_sessions

        async def lesson_start() -> None:
            await asyncio.sleep(0.01)
            order.append("lesson start begins")
            lesson = await world.assembler.start(child(1), [session.items[0].word.item_id, "w-12"])
            order.append("lesson start read the held-out set")
            assert session.items[0].word.item_id not in lesson.planned  # concealed in the window, whoever was first

        async def administration() -> None:
            outcome = await world.assessment.prompt(child(1), session.session_id)
            order.append("administration committed")
            assert isinstance(outcome, A.Prompted)

        await asyncio.gather(administration(), lesson_start())
        assert order == ["administration read the index", "lesson start begins", "administration committed", "lesson start read the held-out set"]

    run(scenario())
