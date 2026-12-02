"""The room simulator (specs/007-evaluation FR-EVL-16, EVL-D25): several simulated children, a seeded turn-taking model and a scripted
teacher.

`RoomSimulator` hosts 3 to 12 personas of a room scenario's roster and decides, minute by minute on the virtual clock, who asks for the
floor: a
quiet child rarely, a dominating child nearly always, the others as their temperament says. Two children asking in the same minute speak
at once
(an overlap: attributed to no one, VOX-I4). Everything is drawn from one seeded generator, so a run replays from its seed (EVL-P2's
rule), and
the output is steps for the room runner and the harness (`Utter`), never audio: at T3 each persona has a synthetic voice and the facts are
injected as `RoomFault`s, never a real child's voice (constitution I, EVL-D28). Lines come from the persona's own synthetic examples.
"""

from __future__ import annotations

import random
from collections.abc import Sequence
from dataclasses import dataclass

from arkacademy.evaluation.domain.room_scenario import Participant

from .room_harness import Known, Teacher, Unattributed, Utter

MIN_PERSONAS = 3
MAX_PERSONAS = 12
CONFIDENCE = 0.95
TEMPERAMENT = {"shy": 0.08, "quiet": 0.08, "chatty": 0.95, "dominating": 0.95}
DEFAULT_TALK = 0.4
LINES = {"ko": ("저요!", "몰라요", "네"), "en": ("Me!", "I do not know", "Yes")}


@dataclass(frozen=True)
class TeacherOperator:
    """A scripted teacher: the commands to apply at minutes of the class, in order (the roster's teacher persona is a script, not a
    model)."""

    commands: tuple[tuple[float, str], ...] = ()

    def steps(self) -> list[Teacher]:
        return [Teacher(command, at) for at, command in sorted(self.commands)]


class RoomSimulator:
    def __init__(self, roster: Sequence[Participant], seed: int, *, share_a_microphone: bool = False) -> None:
        if not MIN_PERSONAS <= len(roster) <= MAX_PERSONAS:
            raise ValueError("a simulated room has 3 to 12 children")
        self.roster, self.seed, self.shared_mic = tuple(roster), seed, share_a_microphone

    def talkativeness(self, child: Participant) -> float:
        return TEMPERAMENT.get(child.persona, DEFAULT_TALK)

    def timeline(self, minutes: int) -> list[Utter]:
        """Who speaks in each minute of the class: eligible children only (consent granted); two at once are an overlap."""
        rng = random.Random(self.seed)
        eligible = [c for c in self.roster if c.consent == "granted"]
        steps: list[Utter] = []
        for minute in range(1, minutes + 1):
            asking = [c for c in eligible if rng.random() < self.talkativeness(c)]
            at = float(minute)
            if len(asking) > 1:
                steps.extend(Utter(c.persona, self.line(c, rng), c.l1, Unattributed("overlap"), at) for c in asking)
            else:
                steps.extend(Utter(c.persona, self.line(c, rng), c.l1, Known(c.persona, "Track", CONFIDENCE), at) for c in asking)
        return steps

    def line(self, child: Participant, rng: random.Random) -> str:
        return rng.choice(LINES[child.l1])
