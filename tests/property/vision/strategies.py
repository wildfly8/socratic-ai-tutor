"""Generators for `VisionSession` evidence (010-vision VIS-I1, VIS-I2, VIS-P1): states that satisfy J and nothing else."""

from __future__ import annotations

from dataclasses import replace

from hypothesis import strategies as st

from socratic_ai_tutor.vision.domain.observation import Observation, ObservationKind, Provenance
from socratic_ai_tutor.vision.domain.session import BufferedFrame, GateView, VisionSession

LABELS = frozenset({"ball", "apple", "cup"})  # a closed list the tests give the session; the product has none until VIS-Q5
FRAME_IDS = st.integers(0, 12).map(lambda n: f"f{n}")
SCOPES = st.frozensets(st.sampled_from(["core", "audio", "research", "vision"]))
EPOCHS = st.integers(0, 3)
DT = st.sampled_from([0.0, 0.1, 0.5, 1.0, 1.9, 2.0, 2.1, 5.0])

provenances = st.builds(Provenance, st.sampled_from(["nuance", "other"]), st.sampled_from(["m-1", "m-2"]), st.floats(0, 100))
plain_kinds = st.sampled_from([k for k in ObservationKind if k is not ObservationKind.OBJECT_SHOWN])
valid_observations = st.one_of(
    st.builds(Observation, plain_kinds, st.floats(0, 1), provenances),
    st.builds(Observation, st.just(ObservationKind.OBJECT_SHOWN), st.floats(0, 1), provenances, st.sampled_from(sorted(LABELS))),
)


def _corrupt(kind: object, confidence: object, provenance: object, label: object = None) -> Observation:
    """An observation that skipped its own validation: the Publish guard must not trust the type."""
    corrupted = object.__new__(Observation)
    for name, value in (("kind", kind), ("confidence", confidence), ("provenance", provenance), ("label", label)):
        object.__setattr__(corrupted, name, value)
    return corrupted


invalid_candidates = st.one_of(
    st.just(_corrupt("confused", 0.8, Provenance("nuance", "m", 1.0))),
    st.just(_corrupt(ObservationKind.FACE_PRESENT, 1.5, Provenance("nuance", "m", 1.0))),
    st.just(_corrupt(ObservationKind.FACE_PRESENT, None, Provenance("nuance", "m", 1.0))),
    st.just(_corrupt(ObservationKind.FACE_PRESENT, 0.5, None)),
    st.just(_corrupt(ObservationKind.OBJECT_SHOWN, 0.5, Provenance("nuance", "m", 1.0), "cat")),  # not in the closed list
    st.just(_corrupt(ObservationKind.FACE_PRESENT, 0.5, Provenance("nuance", "m", 1.0), "ball")),
    st.sampled_from(["confused", {"kind": "face_present"}, None, 5]),
)

views = st.builds(GateView, st.booleans(), st.booleans(), SCOPES, EPOCHS, EPOCHS)


def passing_view(conn_epoch: int) -> GateView:
    return GateView(True, True, frozenset({"core", "vision"}), 1, conn_epoch)


def near_miss_view(conn_epoch: int, broken: int) -> GateView:
    """A view that passes in every conjunct of the capture guard but one: 0 the gate flag, 1 the consent, 2 the `vision`
    scope, 3 the lesson epoch (the connection has been fenced). Random views rarely fail in one place only."""
    view = passing_view(conn_epoch)
    if broken == 0:
        return replace(view, gate_open=False)
    if broken == 1:
        return replace(view, consent_granted=False)
    if broken == 2:
        return replace(view, scopes=view.scopes - {"vision"})
    return replace(view, session_epoch=conn_epoch + 1)


@st.composite
def buffers(draw, now: float, *, fresh_only: bool) -> tuple[BufferedFrame, ...]:
    count = draw(st.integers(0, 4 if fresh_only else 6))
    ids = draw(st.lists(FRAME_IDS, min_size=count, max_size=count, unique=True))
    ages = [draw(st.floats(0, 2.0) if fresh_only else st.floats(0, 6.0)) for _ in ids]
    return tuple(BufferedFrame(i, max(0.0, now - a)) for i, a in zip(ids, ages, strict=True))


@st.composite
def j_p1_states(draw) -> VisionSession:
    """J of VIS-P1: the camera is on only while armed, frames are held only while the camera is on, a closed session holds
    nothing. The rest (ages included) is arbitrary."""
    now = draw(st.floats(0, 50))
    closed = draw(st.booleans())
    armed = False if closed else draw(st.booleans())
    camera = armed and draw(st.booleans())
    buffer = draw(buffers(now, fresh_only=False)) if camera else ()
    return VisionSession(conn_epoch=draw(EPOCHS), labels=LABELS, armed=armed, camera=camera, buffer=buffer,
                         published=tuple(draw(st.lists(valid_observations, max_size=2))), closed=closed, now=now)


@st.composite
def j_i2_states(draw) -> VisionSession:
    """J of VIS-I2: at most four frames, none older than two seconds at the state's own time. The rest is arbitrary."""
    now = draw(st.floats(0, 50))
    return VisionSession(conn_epoch=draw(EPOCHS), labels=LABELS, armed=draw(st.booleans()), camera=draw(st.booleans()),
                         buffer=draw(buffers(now, fresh_only=True)), closed=draw(st.booleans()), now=now)


@st.composite
def j_i1_states(draw) -> VisionSession:
    """J of VIS-I1: everything published is valid. The rest is arbitrary."""
    now = draw(st.floats(0, 50))
    return VisionSession(conn_epoch=draw(EPOCHS), labels=LABELS, armed=draw(st.booleans()), camera=draw(st.booleans()),
                         buffer=draw(buffers(now, fresh_only=False)),
                         published=tuple(draw(st.lists(valid_observations, max_size=3))), closed=draw(st.booleans()), now=now)


# every input of the session, by name: a `pt-step` test runs each name with its own budget of examples, so that a rare input
# (the tap on the indicator, a fence) is not left to the luck of one big draw
COMMANDS = {
    "batch": st.tuples(st.just("batch"), views, DT),
    "batch_passing": st.tuples(st.just("batch_passing"), DT),
    "batch_near_miss": st.tuples(st.just("batch_near_miss"), st.integers(0, 3), DT),
    "camera_on": st.tuples(st.just("camera_on")),
    "camera_off": st.tuples(st.just("camera_off")),
    "capture": st.tuples(st.just("capture"), FRAME_IDS, DT),
    "process": st.tuples(st.just("process"), FRAME_IDS, DT),
    "expire": st.tuples(st.just("expire"), DT),
    "publish": st.tuples(st.just("publish"), st.lists(st.one_of(valid_observations, invalid_candidates), max_size=4)),
    "revoked": st.tuples(st.just("revoked")),
    "scope_changed": st.tuples(st.just("scope_changed")),
    "gate_changed": st.tuples(st.just("gate_changed")),
    "fenced": st.tuples(st.just("fenced"), EPOCHS),
    "close": st.tuples(st.just("close")),
}
commands = st.one_of(*COMMANDS.values())


def view_for(session: VisionSession, command: tuple) -> GateView | None:
    """The gate view a batch command reads (what the guard is evaluated on), or None for any other command."""
    name = command[0]
    if name == "batch":
        return command[1]
    if name == "batch_passing":
        return passing_view(session.conn_epoch)
    if name == "batch_near_miss":
        return near_miss_view(session.conn_epoch, command[1])
    return None


def apply(session: VisionSession, command: tuple):
    name, *arguments = command
    if name in ("batch", "batch_passing", "batch_near_miss"):
        return session.batch(view_for(session, command), session.now + arguments[-1])
    if name in ("capture", "process"):
        *head, dt = arguments
        return getattr(session, name)(*head, session.now + dt)
    if name == "expire":
        return session.expire(session.now + arguments[0])
    return getattr(session, name)(*arguments)
