"""Independent oracles for the room: the predicates of VOX-I1 (room clauses), VOX-I4, VOX-I5 and VOX-I6 written from invariants.md, not
from the code, and the checks of what one input may do (006-voice T050 to T053)."""

from __future__ import annotations

import re

from arkacademy.voice.domain.attribution import Known, Reason, Source, Unattributed
from arkacademy.voice.domain.room import (
    Binding,
    EchoDropped,
    FloorEvent,
    ObserveSpeech,
    RoomConnection,
    RoomMode,
    SendChunk,
    StartOutput,
    StopOutput,
    Track,
    TrackKind,
)
from arkacademy.voice.domain.speech import VerifiedSpeech

BYTES_PER_MS = 32


def child_ids(roster) -> set[str]:
    return {e.participant for e in roster if e.role == "child"}


def eligible_ids(roster) -> set[str]:
    return {e.participant for e in roster if e.role == "child" and e.eligible}


def holders_at(roster, device: str) -> list[str]:
    return sorted(e.participant for e in roster if e.role == "child" and e.device == device)


def subscribed_rule(track: Track, roster) -> bool:
    """VOX-I4 S6 and VOX-I6 S1 from the text: the tracks of the eligible roster, never Lumi's own."""
    if track.kind is TrackKind.LUMI:
        return False
    if track.kind is TrackKind.TEACHER:
        return True
    if track.kind is TrackKind.OWN:
        return track.owner in eligible_ids(roster)
    seated = holders_at(roster, track.track_id)
    return bool(seated) and all(p in eligible_ids(roster) for p in seated)


def teacher_speaking(r: RoomConnection) -> bool:
    return any(t.kind is TrackKind.TEACHER and t.speaking_since is not None for t in r.tracks)


# --- VOX-I1 (room clauses) -------------------------------------------------------------------------------------------------------


def i1_s4(r: RoomConnection) -> bool:
    """out ≠ ⊥ ⇔ mode = Live ∧ a stream is playing; yieldReq ≠ ⊥ ⇒ out = ⊥; a queue waits for a stream; the queue is verified."""
    playing = r.out is not None
    return (
        (not playing or r.mode is RoomMode.LIVE)
        and (r.last_yield is None or not playing)
        and (not r.speech_queue or playing)
        and all(isinstance(m, VerifiedSpeech) for m in r.speech_queue)
        and (not playing or (isinstance(r.out.speech, VerifiedSpeech) and r.out.stream_id < r.next_stream_id))
    )


# --- VOX-I5 ------------------------------------------------------------------------------------------------------------------------


def i5_s1(r: RoomConnection) -> bool:
    return not teacher_speaking(r) or (r.out is None and not r.speech_queue)


def i5_s2(r: RoomConnection) -> bool:
    return r.last_yield is None or r.out is None


def i5_s3(r: RoomConnection) -> bool:
    return r.out is None or (0 <= r.out.played_ms <= r.out.sent_ms and r.out.sent_ms - r.out.played_ms <= r.config.lead_ms)


def i5_s5(r: RoomConnection) -> bool:
    return r.mode is RoomMode.LIVE or (r.out is None and not r.speech_queue)


# --- VOX-I6 ------------------------------------------------------------------------------------------------------------------------


def i6_s1(r: RoomConnection) -> bool:
    return all(not t.subscribed and t.owner is None for t in r.tracks if t.kind is TrackKind.LUMI)


def i6_s2(r: RoomConnection) -> bool:
    """A window for every stream started; the open one is the playing stream's and the last; the others are closed after they began."""
    if len(r.out_windows) != r.next_stream_id - 1:
        return False
    opened = [w for w in r.out_windows if w[1] is None]
    if r.out is None:
        return not opened and all(end >= start for start, end in r.out_windows)
    return len(opened) == 1 and r.out_windows[-1][1] is None and all(end >= start for start, end in r.out_windows[:-1])


# --- VOX-I4 ------------------------------------------------------------------------------------------------------------------------


def i4_s1(r: RoomConnection) -> bool:
    """One record per finalized id; a delivery says what was recorded; no text for an unattributed utterance."""
    ids = [uid for uid, _ in r.heard]
    recorded = dict(r.heard)
    return (
        len(ids) == len(set(ids)) and set(ids) == set(r.finalized)
        and all(
            p.utterance_id in recorded and p.attribution == recorded[p.utterance_id].attribution and p.tau == recorded[p.utterance_id].tau
            and (p.text is None or isinstance(p.attribution, Known))
            and (p.kind == "child") == isinstance(p.attribution, Known)
            for p in r.pending
        )
    )


def i4_s3(r: RoomConnection) -> bool:
    """Bindings are for eligible holders of a subscribed shared track, never above the anchor's ceiling; nothing outlives the room."""
    if r.mode is not RoomMode.LIVE:
        return not r.bindings and not r.invitations and not r.tracks
    shared = {t.track_id: t for t in r.tracks if t.kind is TrackKind.SHARED and t.subscribed}
    return all(
        b.track_id in shared and b.participant in eligible_ids(r.roster) and b.participant in holders_at(r.roster, b.track_id)
        and 0.0 <= b.confidence <= r.config.c_anchor
        for b in r.bindings
    ) and all(
        i.track_id in shared and i.participant in eligible_ids(r.roster) and i.participant in holders_at(r.roster, i.track_id)
        for i in r.invitations
    )


def i4_s4(r: RoomConnection) -> bool:
    return all(h.tau == r.tau for _, h in r.heard)


def i4_s5(r: RoomConnection) -> bool:
    return all((t.owner is not None) == (t.kind is TrackKind.OWN) for t in r.tracks)


def i4_s6(r: RoomConnection) -> bool:
    return all(t.subscribed == subscribed_rule(t, r.roster) for t in r.tracks) and all(
        t.subscribed or (t.speaking_since is None and not t.held) for t in r.tracks
    )


def i4_p(r: RoomConnection) -> bool:
    """(b): every `Known` is at or above the utterance's tau and not above its source's ceiling; a Track source names a participant
    of the roster's kind; (a): one attribution each."""
    for _, h in r.heard:
        a = h.attribution
        if isinstance(a, Known):
            ceiling = r.config.c_track if a.source is Source.TRACK else r.config.c_anchor
            if not (h.tau <= a.confidence <= ceiling):
                return False
        elif not isinstance(a, Unattributed):
            return False
    return True


def j_room(r: RoomConnection) -> bool:
    return all(f(r) for f in (i1_s4, i5_s1, i5_s2, i5_s3, i5_s5, i6_s1, i6_s2, i4_s1, i4_s3, i4_s4, i4_s5, i4_s6, i4_p))


# --- the attribution of one segment, from the text of VOX-I4 and VOX-I6 -------------------------------------------------------------------


def _word_set(text: str) -> set[str]:
    return set(re.findall(r"[^\W_]+", text.casefold()))


def match_share(text: str, lines) -> float:
    heard = _word_set(text)
    return max((len(heard & _word_set(line)) / len(heard) for line in lines), default=0.0) if heard else 0.0


def overlap_of(start: int, end: int, windows) -> list[tuple[int, int]]:
    cells = set()
    for ws, we in windows:
        cells.update(range(max(start, ws), end if we is None else min(end, we)))
    runs: list[tuple[int, int]] = []
    for ms in sorted(cells):
        if runs and runs[-1][1] == ms:
            runs[-1] = (runs[-1][0], ms + 1)
        else:
            runs.append((ms, ms + 1))
    return runs


def expected_finalize(old: RoomConnection, segment, uid: str):
    """`'refused'`, `'echo'`, or `(attribution, new binding or None, removed binding key or None, spent invitation or None)`."""
    track = next((t for t in old.tracks if t.track_id == segment.track_id), None)
    if old.mode is not RoomMode.LIVE or old.tau is None or old.epoch is None or track is None or not track.subscribed:
        return "refused"
    if track.kind not in (TrackKind.OWN, TrackKind.SHARED) or uid in old.finalized:
        return "refused"
    cfg, tau = old.config, old.tau
    parts = overlap_of(segment.start_ms, segment.end_ms, old.out_windows)
    if parts:
        scores = {(s.start, s.end): s.score for s in segment.echo_scores}
        if any(scores.get(p, 1.0) >= cfg.echo_eps for p in parts) or match_share(segment.transcript.text, old.recent_lines) >= cfg.text_theta:
            return "echo"
    if track.kind is TrackKind.OWN:
        confidence = min(cfg.c_track, 1.0 - segment.second_voice)
        return (Known(track.owner, Source.TRACK, confidence) if confidence >= tau else Unattributed(Reason.LOW_CONFIDENCE), None, None, None)
    d = segment.diarization
    if d is None:
        return Unattributed(Reason.MIXED_TRACK_UNBOUND), None, None, None
    if d.overlap or len(d.clusters) >= 2:
        return Unattributed(Reason.OVERLAP), None, None, None
    if not d.clusters or d.clusters[0].cluster_id is None:
        return Unattributed(Reason.UNKNOWN_SPEAKER), None, None, None
    cluster = d.clusters[0]
    key = (track.track_id, cluster.cluster_id)
    bound = next((b for b in old.bindings if (b.track_id, b.cluster_id) == key), None)
    invitation = next((i for i in old.invitations if i.track_id == track.track_id and i.from_ms <= segment.start_ms < i.until_ms), None)
    if invitation is not None:
        if bound is not None and bound.participant != invitation.participant:
            return Unattributed(Reason.MIXED_TRACK_UNBOUND), None, key, invitation
        own = min(cluster.confidence, cfg.c_anchor)
        merged = min(cluster.confidence, own)
        attribution = Known(invitation.participant, Source.DIARIZATION, merged) if merged >= tau else Unattributed(Reason.LOW_CONFIDENCE)
        return attribution, Binding(track.track_id, cluster.cluster_id, invitation.participant, own), key, invitation
    if bound is None:
        return Unattributed(Reason.MIXED_TRACK_UNBOUND), None, None, None
    merged = min(cluster.confidence, bound.confidence)
    return (Known(bound.participant, Source.DIARIZATION, merged) if merged >= tau else Unattributed(Reason.LOW_CONFIDENCE)), None, None, None


# --- what one input may do ----------------------------------------------------------------------------------------------------------


def check_room_step(old: RoomConnection, new: RoomConnection, effects: tuple, command: tuple, segment=None) -> None:
    name = command[0]
    starts = [e for e in effects if isinstance(e, StartOutput)]
    stops = [e for e in effects if isinstance(e, StopOutput)]
    chunks = [e for e in effects if isinstance(e, SendChunk)]
    assert len(starts) <= 1, "two streams started by one input"
    finished = name in ("tts_done", "tts_done_current") and old.out is not None and new.out is not old.out and not stops
    if starts:
        assert isinstance(starts[0].speech, VerifiedSpeech) and not starts[0].speech.event_id.startswith("forged-"), "unverified speech played"
        assert new.out is not None and new.out.speech is starts[0].speech and new.out.stream_id == old.next_stream_id
        assert old.mode is RoomMode.LIVE and not teacher_speaking(new), "a stream started while a teacher speaks"
        assert old.out is None or finished, "a stream started over a playing one"
        assert new.out_windows[-1] == (command[-1], None)
        assert new.last_yield is None
    if old.out is not None and (new.out is None or new.out.stream_id != old.out.stream_id):
        assert finished or stops, "a stream vanished unstopped"
        if stops:
            assert not chunks, "a chunk was sent in the step that stopped the stream"
    if chunks:
        assert name in ("chunk", "chunk_current") and old.out is not None and chunks[0].stream_id == old.out.stream_id
        assert new.out.sent_ms - new.out.played_ms <= old.config.lead_ms, "beyond the lead"
        assert new.out.sent_ms == old.out.sent_ms + len(chunks[0].pcm) // BYTES_PER_MS
    # a teacher's onset stops Lumi in the same step (VOX-I5 (a), (b))
    if name == "vad_on" and old.mode is RoomMode.LIVE:
        track = next((t for t in old.tracks if t.track_id == command[1]), None)
        if track is not None and track.kind is TrackKind.TEACHER and track.subscribed:
            assert new.out is None and new.speech_queue == (), "the teacher's onset left a stream playing"
    if name == "yield_" and old.mode is RoomMode.LIVE:
        assert new.out is None and new.speech_queue == () and not starts
        assert new.last_yield == (command[1], command[2])
    if name == "speak" and old.mode is RoomMode.LIVE and teacher_speaking(old):
        assert new.out == old.out and new.speech_queue == old.speech_queue and not starts, "a Speak was accepted while a teacher speaks"
    if name == "vad_on" and old.mode is RoomMode.LIVE:
        track = next((t for t in old.tracks if t.track_id == command[1]), None)
        if track is not None and track.subscribed and track.speaking_since is None:
            inside = any(ws <= command[2] and (we is None or command[2] < we) for ws, we in old.out_windows)
            floor = [e for e in effects if isinstance(e, FloorEvent)]
            if track.kind is TrackKind.TEACHER:
                assert floor and floor[0].track_kind == "teacher" and floor[0].event == "started" and floor[0].owner is None
            elif inside:
                assert not floor and new.track(command[1]).held, "an echo window's speech was announced before its score is known"
            else:
                assert floor and floor[0].event == "started" and not new.track(command[1]).held
    if name == "sustain" and old.mode is RoomMode.LIVE:
        track = next((t for t in old.tracks if t.track_id == command[1]), None)
        if track is not None and track.subscribed and track.speaking_since is not None and track.kind in (TrackKind.OWN, TrackKind.SHARED):
            since, at, score = track.speaking_since, command[2], command[3]
            cfg = old.config
            if at <= since or (overlap_of(since, at, old.out_windows) and (score is None or score >= cfg.echo_eps)):
                assert (new, effects) == (old, ()), "speech in an echo window moved before its score was known"
            else:
                should_yield = old.yield_to_children and old.out is not None and at - since >= cfg.barge_ms
                assert (old.out is not None and new.out is None) == should_yield
                assert stops == ([StopOutput(old.out.stream_id, old.out.speech.event_id, "child_spoke")] if should_yield else [])
                assert new.track(command[1]).announced and not new.track(command[1]).held
    # windows are only appended in the step that starts a stream, and closed (never reopened) when it ends (VOX-I6 S2)
    assert new.out_windows[: len(old.out_windows) - 1] == old.out_windows[:-1] or not old.out_windows
    assert len(new.out_windows) == len(old.out_windows) + len(starts)
    # an echo never makes an utterance, a floor event or a yield (VOX-I6)
    if name == "finalize":
        expected = expected_finalize(old, segment, command[2])
        floor = [e for e in effects if isinstance(e, FloorEvent)]
        assert not floor and not stops, "finalize emits no floor event and no yield"
        if expected == "refused":
            assert new.heard == old.heard and new.pending == old.pending and new.finalized == old.finalized
        elif expected == "echo":
            assert [type(e) for e in effects] == [EchoDropped]
            assert new.heard == old.heard and new.pending == old.pending and new.echo_dropped == old.echo_dropped + 1
        else:
            attribution, binding, removed, spent = expected
            assert new.heard[:-1] == old.heard and new.heard[-1][0] == command[2]
            recorded = new.heard[-1][1]
            assert recorded.attribution == attribution and recorded.tau == old.tau and recorded.track_id == segment.track_id
            assert new.pending[-1].attribution == attribution and new.pending[-1].utterance_id == command[2]
            assert new.pending[-1].text == (segment.transcript.text if isinstance(attribution, Known) else None)
            wanted = [b for b in old.bindings if (b.track_id, b.cluster_id) != removed]
            assert sorted(new.bindings, key=repr) == sorted(wanted + ([binding] if binding else []), key=repr)
            assert new.invitations == tuple(i for i in old.invitations if i is not spent)
    else:
        assert new.heard[: len(old.heard)] == old.heard, "a recorded attribution changed (write-once)"
        # a binding is created only by an anchored observation, which only `finalize` can be (VOX-I4 S3)
        assert all(b in old.bindings for b in new.bindings), "a binding was made by something other than an anchored observation"
    # nothing but `deliver` delivers, and a delivery says what was recorded, with no text for the unattributed (FAC-I6)
    for effect in effects:
        if isinstance(effect, ObserveSpeech):
            assert name == "deliver" and old.pending and effect.utterance_id == old.pending[0].utterance_id and effect.epoch == old.epoch
            assert effect.attribution == dict(old.heard)[effect.utterance_id].attribution
            assert (effect.text is None) == (not isinstance(effect.attribution, Known))
    if name == "deliver":
        assert (old.mode is RoomMode.CLOSED or old.fenced or old.epoch is None or not old.pending) == (not effects)
    # the frozen values are frozen (VOX-I4 S4)
    if old.tau is not None:
        assert new.tau == old.tau and new.yield_to_children == old.yield_to_children
    if old.epoch is not None:
        assert new.epoch == old.epoch
    # a closed room stays closed and silent
    if old.mode is RoomMode.CLOSED:
        assert new.mode is RoomMode.CLOSED and new.out is None and not starts
