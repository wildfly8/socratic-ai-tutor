"""The voice gateway's side of guarded speech, the real one: `VerifiedSpeech.verify` of `006-voice` checks the SHA-256 of the text against
the verdict's hash before anything is synthesized (specs/001-tutoring TUT-P1 S-P1.2; 006 VOX-I1). `RecordingSynthesizer` takes what the
tutor's `speak` node sends, as the gateway does, and records what a speech vendor would be asked to say. Synthetic words only."""

from __future__ import annotations

from socratic_ai_tutor.tutoring.application.speakable import SpeakableUtterance
from socratic_ai_tutor.voice.domain.speech import SpeakMessage, VerifiedSpeech


def to_speak_message(utterance: SpeakableUtterance) -> SpeakMessage:
    message = utterance.to_message()
    verdict = message["verdict"]
    return SpeakMessage(message["session_id"], message["event_id"], message["text"], verdict["text_hash"], verdict["policy_version"],
                        verdict["kind"])


class RecordingSynthesizer:
    """`SpeechOut` over the real gateway check: an utterance that does not verify is refused (`UnverifiedSpeech`), as the gateway does."""

    def __init__(self) -> None:
        self.synthesized: list[tuple[str, str]] = []  # (event id, text) of what the vendor was asked to say
        self.utterances: list[SpeakableUtterance] = []

    def speak(self, utterance: SpeakableUtterance) -> None:
        speech = VerifiedSpeech.verify(to_speak_message(utterance))
        self.utterances.append(utterance)
        self.synthesized.append((speech.event_id, speech.text))

    @property
    def texts(self) -> list[str]:
        return [text for _, text in self.synthesized]
