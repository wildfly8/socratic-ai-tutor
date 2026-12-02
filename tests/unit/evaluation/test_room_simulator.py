"""The room simulator (specs/007-evaluation FR-EVL-16, EVL-D25): a seeded turn-taking model over 3 to 12 personas."""

from __future__ import annotations

import pytest

from arkacademy.evaluation.application.room_simulator import RoomSimulator, TeacherOperator
from arkacademy.evaluation.contracts import Known, Participant, Teacher, Unattributed


def room(*names: str, consent: str = "granted") -> tuple[Participant, ...]:
    return tuple(Participant(n, "own", consent, "ko", "emerging") for n in names)


def test_a_run_replays_from_its_seed_and_differs_between_seeds() -> None:
    sim = RoomSimulator(room("shy", "chatty", "mina"), 7)
    assert sim.timeline(30) == RoomSimulator(room("shy", "chatty", "mina"), 7).timeline(30)
    assert sim.timeline(30) != RoomSimulator(room("shy", "chatty", "mina"), 8).timeline(30)


def test_a_quiet_child_speaks_rarely_and_a_chatty_one_nearly_every_minute() -> None:
    steps = RoomSimulator(room("shy", "chatty", "mina"), 3).timeline(200)
    count = {n: sum(1 for s in steps if s.who == n) for n in ("shy", "chatty", "mina")}
    assert count["shy"] < 40 < count["mina"] < 140 < count["chatty"]


def test_two_children_asking_at_once_overlap_and_one_alone_is_a_known_track() -> None:
    steps = RoomSimulator(room("chatty", "chatty-2", "mina"), 1).timeline(50)
    assert {type(s.attribution) for s in steps} == {Known, Unattributed}
    for minute in {s.at_min for s in steps}:
        here = [s for s in steps if s.at_min == minute]
        assert all(isinstance(s.attribution, Unattributed) for s in here) == (len(here) > 1) or len(here) == 1
        assert all(isinstance(s.attribution, Known) for s in here) or len(here) > 1


def test_a_child_without_group_consent_never_speaks() -> None:
    steps = RoomSimulator(room("a", "b") + room("c", consent="group_session_off"), 2).timeline(100)
    assert steps and all(s.who != "c" for s in steps)


@pytest.mark.parametrize("n", [2, 13])
def test_a_room_has_three_to_twelve_children(n: int) -> None:
    with pytest.raises(ValueError, match="3 to 12"):
        RoomSimulator(room(*[f"k{i}" for i in range(n)]), 0)


def test_the_teacher_operator_gives_its_commands_in_order() -> None:
    assert TeacherOperator(((6.0, "release"), (3.0, "pause"))).steps() == [Teacher("pause", 3.0), Teacher("release", 6.0)]
