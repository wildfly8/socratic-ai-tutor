"""Generators for `RoomConnection` evidence (006-voice T050 to T053; VOX-I1 room clauses, VOX-I4, VOX-I5, VOX-I6).

`room_states` draws states that satisfy the strengthened invariants J of VOX-I1 (room), VOX-I4, VOX-I5 and VOX-I6 together, and nothing
else: every other field is arbitrary, reachable or not, which makes `pt-step` an inductiveness check and not a replay of reachable runs.
`room_commands` draws every input, forged owner tags, stale streams and unknown tracks included. `apply` performs one command. The
predicates that decide whether a state satisfies J are in `room_oracles.py`, written from the spec and not from the code.
"""

from __future__ import annotations

from hypothesis import strategies as st

from arkacademy.voice.domain.attribution import Cluster, Diarization, Known, Reason, Source, Unattributed
from arkacademy.voice.domain.connection import Transcript
from arkacademy.voice.domain.echo import EchoScore
from arkacademy.voice.domain.room import (
    BYTES_PER_MS,
    YIELD_CAUSES,
    Binding,
    Heard,
    Invitation,
    PendingSpeech,
    RoomConfig,
    RoomConnection,
    RoomMode,
    RosterEntry,
    Segment,
    Stream,
    Track,
    TrackKind,
)
from tests.property.voice.room_oracles import subscribed_rule
from tests.property.voice.strategies import forged_messages, valid_messages, verified_speeches

CONFIG = RoomConfig()
CHILDREN = ("ann", "ben", "cho", "dae")
DEVICES = ("dev-1", "dev-2")
TEACHER = "teacher-1"
OWN_TRACKS = {name: f"trk-{name}" for name in CHILDREN}
TRACK_IDS = (*OWN_TRACKS.values(), *DEVICES, "trk-teacher", "trk-lumi")
WORDS = ("brave", "can you say brave", "great job", "i like it", "hello", "who tries even when scared")
TAUS = st.sampled_from([0.5, 0.7, 0.8, 0.9, 1.0])
TIMES = st.integers(0, 20_000)
CHUNKS = st.integers(1, 30).map(lambda ms: b"\x01\x00" * (ms * BYTES_PER_MS // 2))


def new_room(**changes) -> RoomConnection:
    return RoomConnection("room-conn-synthetic", "class-synthetic", "room-synthetic", **changes)


@st.composite
def rosters(draw) -> tuple[RosterEntry, ...]:
    entries = []
    for name in CHILDREN:
        if draw(st.booleans()):
            entries.append(RosterEntry(name, "child", draw(st.booleans()), draw(st.sampled_from([None, None, *DEVICES]))))
    if draw(st.booleans()):
        entries.append(RosterEntry(TEACHER, "teacher", True))
    return tuple(entries)


def holders(roster: tuple[RosterEntry, ...], device: str) -> list[str]:
    return sorted(e.participant for e in roster if e.role == "child" and e.device == device)


@st.composite
def attributions(draw, tau: float, config: RoomConfig = CONFIG):
    """An attribution that satisfies VOX-I4 (b): `Known` only at or above tau, and not above its source's ceiling."""
    if draw(st.booleans()):
        return Unattributed(draw(st.sampled_from(list(Reason))))
    source = draw(st.sampled_from(list(Source)))
    ceiling = config.c_track if source is Source.TRACK else config.c_anchor
    if ceiling < tau:
        return Unattributed(Reason.LOW_CONFIDENCE)
    return Known(draw(st.sampled_from(CHILDREN)), source, draw(st.sampled_from([tau, (tau + ceiling) / 2, ceiling])))


@st.composite
def room_states(draw, *, mode: RoomMode | None = None) -> RoomConnection:
    mode = mode or draw(st.sampled_from([RoomMode.LIVE, RoomMode.LIVE, RoomMode.LIVE, RoomMode.CONNECTING, RoomMode.CLOSED]))
    live = mode is RoomMode.LIVE
    tau = draw(TAUS) if mode is not RoomMode.CONNECTING else None
    roster = draw(rosters()) if live else ()
    # --- the tracks: subscribed exactly as the rule says (VOX-I4 S6), Lumi's never (VOX-I6 S1)
    tracks = []
    if live:
        for name in draw(st.lists(st.sampled_from(TRACK_IDS), unique=True, max_size=6)):
            kind = (
                TrackKind.LUMI if name == "trk-lumi" else TrackKind.TEACHER if name == "trk-teacher"
                else TrackKind.SHARED if name in DEVICES else TrackKind.OWN
            )
            owner = name.removeprefix("trk-") if kind is TrackKind.OWN else None
            track = Track(name, kind, owner)
            tracks.append(Track(name, kind, owner, subscribed=subscribed_rule(track, roster)))
    # --- the outbound voice and its windows (VOX-I6 S2), the queue, and the lead (VOX-I5 S3)
    started = draw(st.integers(0, 4)) if mode is not RoomMode.CONNECTING else 0
    speaking_out = live and started > 0 and draw(st.booleans())
    teacher_speaks = live and not speaking_out and draw(st.booleans())
    windows = []
    clock = 0
    for index in range(started):
        begin = clock + draw(st.integers(0, 500))
        is_open = speaking_out and index == started - 1
        end = None if is_open else begin + draw(st.integers(0, 2000))
        windows.append((begin, end))
        clock = begin if end is None else end
    out = None
    if speaking_out:
        played = draw(st.integers(0, 1500))
        sent = played + draw(st.integers(0, CONFIG.lead_ms))
        out = Stream(started, draw(verified_speeches), windows[-1][0], sent, played)
    queue = tuple(draw(st.lists(verified_speeches, max_size=2))) if speaking_out else ()
    lines = tuple(draw(st.lists(st.sampled_from(WORDS), max_size=3)))
    last_yield = (draw(st.sampled_from(sorted(YIELD_CAUSES))), draw(TIMES)) if live and out is None and draw(st.booleans()) else None
    # --- speaking tracks: a teacher only while nothing plays
    shaped = []
    for track in tracks:
        speaking = (
            track.subscribed and track.kind is not TrackKind.LUMI
            and (track.kind is not TrackKind.TEACHER or teacher_speaks) and draw(st.booleans())
        )
        if speaking:
            held = track.kind is not TrackKind.TEACHER and draw(st.booleans())
            track = Track(track.track_id, track.kind, track.owner, True, draw(TIMES), held, draw(st.booleans()))
        shaped.append(track)
    # --- bindings and invitations: only for eligible holders of a subscribed shared track (VOX-I4 S3)
    bindings, invitations = [], []
    for track in shaped:
        if track.kind is TrackKind.SHARED and track.subscribed:
            present = holders(roster, track.track_id)
            for cluster in draw(st.lists(st.sampled_from(["c1", "c2", "c3"]), unique=True, max_size=2)):
                bindings.append(Binding(track.track_id, cluster, draw(st.sampled_from(present)), draw(st.sampled_from([0.0, 0.5, 0.8, CONFIG.c_anchor]))))
            if draw(st.booleans()):
                begin = draw(TIMES)
                invitations.append(Invitation(track.track_id, draw(st.sampled_from(present)), begin, begin + draw(st.integers(1, 5000))))
    # --- what was heard (VOX-I4 S1, S4)
    heard, pending, finalized = [], [], []
    for index in range(draw(st.integers(0, 3)) if live and tau is not None else 0):
        uid = f"utt-{index}"
        attribution = draw(attributions(tau))
        heard.append((uid, Heard(attribution, tau, draw(st.sampled_from(TRACK_IDS)), draw(st.integers(0, 500)), draw(st.integers(1, 3000)))))
        finalized.append(uid)
        if draw(st.booleans()):
            known = isinstance(attribution, Known)
            pending.append(PendingSpeech(uid, attribution, tau, "child" if known else "unknown", 1000, "brave" if known else None, draw(TIMES)))
    return new_room(
        epoch=draw(st.integers(0, 6)) if live or mode is RoomMode.CLOSED else None,
        tau=tau,
        yield_to_children=draw(st.booleans()),
        mode=mode,
        roster=roster,
        tracks=tuple(shaped),
        bindings=tuple(bindings),
        invitations=tuple(invitations),
        out=out,
        speech_queue=queue,
        out_windows=tuple(windows),
        next_stream_id=started + 1,
        recent_lines=lines,
        last_yield=last_yield,
        finalized=frozenset(finalized),
        heard=tuple(heard),
        pending=tuple(pending),
        echo_dropped=draw(st.integers(0, 3)),
        fenced=mode is RoomMode.CLOSED and draw(st.booleans()),
    )


# --- inputs ------------------------------------------------------------------------------------------------------------------

track_names = st.sampled_from([*TRACK_IDS, "trk-unknown"])
participants = st.sampled_from([*CHILDREN, TEACHER, "stranger"])
UTTERANCE_IDS = st.integers(0, 6).map(lambda n: f"utt-{n}")
transcripts = st.sampled_from(WORDS).map(lambda w: Transcript(w, ((w, 0.9),), 0.9, ("en",), 0.0))


@st.composite
def diarizations(draw) -> Diarization | None:
    shape = draw(st.sampled_from(["none", "one", "one", "two", "overlap", "unknown", "empty"]))
    cluster = st.builds(Cluster, st.sampled_from(["c1", "c2", "c3"]), st.sampled_from([0.4, 0.8, 0.95, 1.0]))
    if shape == "none":
        return None
    if shape == "one":
        return Diarization((draw(cluster),))
    if shape == "two":
        return Diarization((draw(cluster), Cluster("c-other", 0.9)))
    if shape == "overlap":
        return Diarization((draw(cluster),), overlap=True)
    if shape == "unknown":
        return Diarization((Cluster(None, 0.9),))
    return Diarization(())


@st.composite
def segment_specs(draw) -> dict:
    start = draw(st.integers(0, 20_000))
    return {
        "track_id": draw(track_names),
        "start_ms": start,
        "end_ms": start + draw(st.integers(1, 4000)),
        "transcript": draw(transcripts),
        "second_voice": draw(st.sampled_from([0.0, 0.05, 0.1, 0.3, 0.9])),
        "diarization": draw(diarizations()),
        "scores": draw(st.lists(st.sampled_from([0.0, 0.1, 0.29, 0.3, 0.8]), max_size=3)),
        "scored": draw(st.booleans()),
        "pick": draw(st.none() | st.integers(0, 8)),  # aim at one of the state's own tracks
        "aim": draw(st.sampled_from(["free", "invitation", "window"])),  # start inside an invitation's window, or near an echo window
    }


def build_segment(room: RoomConnection, spec: dict) -> Segment:
    """A segment whose reference scores are over exactly the overlap with the room's echo windows (the runner's duty)."""
    track_id = room.tracks[spec["pick"] % len(room.tracks)].track_id if spec["pick"] is not None and room.tracks else spec["track_id"]
    start, end = spec["start_ms"], spec["end_ms"]
    if spec["aim"] == "invitation" and room.invitations:
        invitation = next((i for i in room.invitations if i.track_id == track_id), room.invitations[0])
        track_id, start = invitation.track_id, invitation.from_ms + spec["start_ms"] % max(1, invitation.until_ms - invitation.from_ms)
        end = start + (spec["end_ms"] - spec["start_ms"])
    elif spec["aim"] == "window" and room.out_windows:
        begin = room.out_windows[spec["start_ms"] % len(room.out_windows)][0]
        start = max(0, begin - spec["start_ms"] % 300)
        end = start + (spec["end_ms"] - spec["start_ms"])
    scores = ()
    if spec["scored"]:
        overlap = room.echo_overlap(start, end)
        values = spec["scores"] or [0.0]
        scores = tuple(EchoScore(lo, hi, values[i % len(values)]) for i, (lo, hi) in enumerate(overlap))
    return Segment(track_id, start, end, spec["transcript"], spec["second_voice"], spec["diarization"], scores)


room_commands = st.one_of(
    st.tuples(st.just("subscribe"), rosters()),
    st.tuples(st.just("track_started"), track_names, st.sampled_from(list(TrackKind)), st.none() | participants),
    st.tuples(st.just("track_ended"), track_names),
    st.tuples(st.just("vad_on"), track_names, TIMES),
    st.tuples(st.just("vad_off"), track_names, TIMES),
    st.tuples(st.just("sustain"), track_names, TIMES, st.none() | st.sampled_from([0.0, 0.1, 0.3, 0.9])),
    st.tuples(st.just("speak"), valid_messages, TIMES),
    st.tuples(st.just("speak"), forged_messages, TIMES),
    st.tuples(st.just("chunk_current"), CHUNKS, TIMES),
    st.tuples(st.just("chunk"), st.integers(0, 6), CHUNKS, TIMES),
    st.tuples(st.just("tick"), TIMES),
    st.tuples(st.just("tts_done_current"), TIMES),
    st.tuples(st.just("tts_done"), st.integers(0, 6), TIMES),
    st.tuples(st.just("yield_"), st.sampled_from(sorted(YIELD_CAUSES)), TIMES),
    st.tuples(st.just("invite"), track_names, participants, TIMES, st.integers(1, 5000)),
    st.tuples(st.just("finalize"), segment_specs(), UTTERANCE_IDS, TIMES),
    st.tuples(st.just("deliver")),
    st.tuples(st.just("ack"), UTTERANCE_IDS),
    st.tuples(st.just("write_audio"), track_names),
    st.tuples(st.just("fence"), st.integers(0, 8)),
    st.tuples(st.just("disconnect"), st.sampled_from(["ended", "error", "facilitator_lost"])),
    st.tuples(st.just("opened"), st.integers(0, 6), TAUS, rosters(), st.booleans()),
)


def apply(room: RoomConnection, command: tuple) -> tuple[RoomConnection, tuple]:
    name, *arguments = command
    if name == "chunk_current":
        name, arguments = "chunk", [room.out.stream_id if room.out else 0, *arguments]
    elif name == "tts_done_current":
        name, arguments = "tts_done", [room.out.stream_id if room.out else 0, *arguments]
    elif name == "finalize":
        arguments = [build_segment(room, arguments[0]), *arguments[1:]]
    elif name == "invite":
        track_id, participant, begin, length = arguments
        arguments = [track_id, participant, begin, begin + length]
    elif name == "opened":
        epoch, tau, roster, yield_to_children = arguments
        return room.opened(epoch, tau, roster, yield_to_children=yield_to_children)
    return getattr(room, name)(*arguments)


# the commands that decide attribution and echo, weighted for VOX-I4 and VOX-I6
attribution_commands = st.one_of(
    *[st.tuples(st.just("finalize"), segment_specs(), UTTERANCE_IDS, TIMES)] * 6,
    *[st.tuples(st.just("invite"), track_names, participants, TIMES, st.integers(1, 5000))] * 2,
    st.tuples(st.just("subscribe"), rosters()),
    st.tuples(st.just("track_started"), track_names, st.sampled_from(list(TrackKind)), st.none() | participants),
    st.tuples(st.just("track_ended"), track_names),
    st.tuples(st.just("deliver")),
    st.tuples(st.just("ack"), UTTERANCE_IDS),
    st.tuples(st.just("write_audio"), track_names),
    st.tuples(st.just("disconnect"), st.sampled_from(["ended", "error", "facilitator_lost"])),
)


floor_commands = st.one_of(
    *[st.tuples(st.just("speak"), valid_messages, TIMES)] * 3,
    *[st.tuples(st.just("chunk_current"), CHUNKS, TIMES)] * 3,
    *[st.tuples(st.just("tick"), TIMES)] * 2,
    st.tuples(st.just("tts_done_current"), TIMES),
    st.tuples(st.just("tts_done"), st.integers(0, 6), TIMES),
    st.tuples(st.just("chunk"), st.integers(0, 6), CHUNKS, TIMES),
    *[st.tuples(st.just("yield_"), st.sampled_from(sorted(YIELD_CAUSES)), TIMES)] * 2,
    *[st.tuples(st.just("vad_on"), track_names, TIMES)] * 3,
    st.tuples(st.just("vad_off"), track_names, TIMES),
    *[st.tuples(st.just("sustain"), track_names, TIMES, st.none() | st.sampled_from([0.0, 0.1, 0.3, 0.9]))] * 2,
    st.tuples(st.just("track_started"), track_names, st.sampled_from(list(TrackKind)), st.none() | participants),
    st.tuples(st.just("subscribe"), rosters()),
    st.tuples(st.just("fence"), st.integers(0, 8)),
    st.tuples(st.just("disconnect"), st.sampled_from(["ended", "error", "facilitator_lost"])),
)

echo_commands = st.one_of(
    *[st.tuples(st.just("finalize"), segment_specs(), UTTERANCE_IDS, TIMES)] * 5,
    *[st.tuples(st.just("speak"), valid_messages, TIMES)] * 2,
    st.tuples(st.just("tts_done_current"), TIMES),
    st.tuples(st.just("yield_"), st.sampled_from(sorted(YIELD_CAUSES)), TIMES),
    st.tuples(st.just("chunk_current"), CHUNKS, TIMES),
    *[st.tuples(st.just("vad_on"), track_names, TIMES)] * 2,
    st.tuples(st.just("vad_off"), track_names, TIMES),
    *[st.tuples(st.just("sustain"), track_names, TIMES, st.none() | st.sampled_from([0.0, 0.1, 0.29, 0.3, 0.9]))] * 3,
    st.tuples(st.just("subscribe"), rosters()),
    st.tuples(st.just("disconnect"), st.sampled_from(["ended", "error", "facilitator_lost"])),
)
