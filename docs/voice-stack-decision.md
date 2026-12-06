# Voice stack decision: free, open source, self-hostable

**Status**: chosen 2026-12-05 (Pacific) on the owner's instruction "choose a free-tier open source platform including transport and
voice recognition and synthesis". It closes VOX-Q17 of `specs/006-voice` as a **build decision**; the owner can veto it, and the
bake-off (VOX-D3) can still replace a speech model. Nothing reaches a real learner: that stays the owner's word (AGENTS.md).

## The choice

| Layer | Choice | Licence | Why |
|---|---|---|---|
| Transport (WebRTC) | **LiveKit server**, self-hosted (Docker, one VM); LiveKit Cloud's free Build plan for development only | Apache-2.0 | Built for one learner and one programmatic participant; the browser uses the LiveKit JS client in the existing talk screen; the audio never has to leave our host |
| Agent side | The gateway joins the room with the LiveKit **Python rtc SDK**, behind the existing `RoomBridge` / `PlatformRoom` port (T107a is built); the Agents framework is not needed | Apache-2.0 | Our endpointer (VOX-D23) decides turns, so LiveKit's separately licensed turn-detection models and their inference allowance are not used |
| Voice activity | **Silero VAD** behind the `Vad` port (the Pipecat adapter of T031 is not needed) | MIT | Already planned (VOX-D2) |
| Recognition (STT) | **faster-whisper** (CTranslate2) with an English Whisper model (`small.en` or `distil-small.en`), run on each endpointed utterance; keyterms through its `hotwords` and prompt | MIT (code and weights) | Free, runs on CPU, English-only models are small and accurate on domain terms; the bake-off compares it with Moonshine and Vosk (both open source) |
| Synthesis (TTS) | **Kokoro-82M** | Apache-2.0 weights; its phonemizer `espeak-ng` is GPL-3.0 | Small, natural, runs on CPU, English voices |
| Fallback | The WebSocket transport that is already built (VOX-D22) | own code | Works without a media server |

## What "free tier" means here
- **Self-hosted**: no licence fee for any layer; the cost is the host (a small VM; a cloud's always-free ARM VM may be enough for
  one learner at a time, to confirm). No audio, text or transcript goes to a third-party processor.
- **LiveKit Cloud Build plan** (development only): per the vendor's docs as found in search on 2026-12-05, $0, 1,000 agent-session
  minutes, 5 concurrent sessions, a hard cap; the sources disagree on other allowances. Not for learners (a hosted processor).

## Things to confirm or decide (none is silently assumed)
1. **Not verified from the sources themselves** (the vendors' pages were not all reachable): the licences of faster-whisper, the
   Whisper weights, Silero and Moonshine, and that the Python rtc SDK carries no extra terms. Confirm on each repository before the first install.
2. **GPL-3.0 in the TTS chain** (`espeak-ng`): acceptable for a server-side service that is not distributed, the same reasoning as
   the accepted LGPL psycopg family, but it is a licence decision for the owner (the decision of 2026-12-03 covered LGPL only).
3. **Latency**: FR-VOX-8 asks for a final transcript within 250 ms of the end of speech. Whisper on CPU will probably not meet it
   for long utterances; the bake-off measures it, and a streaming model (Moonshine, Vosk) or a GPU is the remedy. Not measured yet.
4. **Processor registry and disclosure**: self-hosting adds no third party, so the registry rows are `self-hosted`; whether the
   guardian and adult disclosure text changes is the owner's (FAM-D11).
5. Hosting, region and who pays for the VM (PLT-Q5, PLT-Q16, PLT-Q17); the tutor's voice and name (VOX-Q3).
