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

## Built 2026-12-06 (T031, T033, T036, T110, T111; T107b and T112 in part)
The adapters of this table exist behind the ports, tested with fake models and a fake SDK: `asr_faster_whisper.py`, `tts_kokoro.py`, `vad_silero.py`,
`transport_livekit.py`, `livekit_tokens.py` in `src/socratic_ai_tutor/voice/adapters/`. Models are read from pinned local directories and never downloaded
at run time; the deployment supplies them, with the spaCy model `en_core_web_sm` (not on PyPI). No real Whisper or Kokoro model and no LiveKit server was run
in the build environment, and no latency was measured (item 3 stands).

## What "free tier" means here
- **Self-hosted**: no licence fee for any layer; the cost is the host (a small VM; a cloud's always-free ARM VM may be enough for
  one learner at a time, to confirm). No audio, text or transcript goes to a third-party processor.
- **LiveKit Cloud Build plan** (development only): per the vendor's docs as found in search on 2026-12-05, $0, 1,000 agent-session
  minutes, 5 concurrent sessions, a hard cap; the sources disagree on other allowances. Not for learners (a hosted processor).

## Things to confirm or decide (none is silently assumed)
1. **Licences, read from the installed packages' metadata on 2026-12-06** (T110; the table with versions is in
   `specs/006-voice/plan.md`, "Dependencies of the speech adapters"): faster-whisper 1.2.1 MIT, ctranslate2 4.9.2 MIT, onnxruntime 1.32.0 MIT,
   numpy 2.5.5 BSD-3-Clause and others, livekit 1.3.0, livekit-api 2.0.1 and livekit-protocol 2.0.1 Apache-2.0, silero-vad 6.3 MIT (classifier),
   kokoro and misaki 0.9.4 Apache-2.0, spaCy 3.8.18 MIT, torch 2.15.0 Apache-2.0 AND BSD-3-Clause AND MIT and others. **Still not verified**: the
   Whisper weights' licence (no weights could be fetched from the build environment: the weights' host is refused by the proxy), Silero's model file
   (read from the silero-vad wheel, MIT by its classifier), and Moonshine (not installed, not needed unless the bake-off asks for it). Confirm at the sources
   before the first deployment. LiveKit's turn-detection models are not used.
2. **OWNER DECISION PENDING, GPL and LGPL in the TTS chain.** Kokoro's English path pulls `phonemizer-fork` 3.3.2 (**GPL-3.0-or-later**), `espeakng-loader`
   0.2.4 (it bundles the espeak-ng library, GPL-3.0 upstream; **its metadata names no licence at all**) and `num2words` 0.5.14 (LGPL). Acceptable
   for a server-side service that is not distributed, the same reasoning as the accepted LGPL psycopg family, but it is a licence decision for the owner (the
   decision of 2026-12-03 covered LGPL only). They are isolated in the optional dependency group `voice-speech` of `pyproject.toml`, which Dependency Rule 4's walk
   does not read, so nothing in the core carries them; if the owner declines, Kokoro's G2P or the voice is replaced. Also in the group: the default Linux
   `torch` wheel pulls NVIDIA's CUDA libraries (a proprietary licence): install the CPU-only wheel on a server.
3. **Latency**: FR-VOX-8 asks for a final transcript within 250 ms of the end of speech. Whisper on CPU will probably not meet it
   for long utterances; the bake-off measures it, and a streaming model (Moonshine, Vosk) or a GPU is the remedy. Not measured yet.
4. **Processor registry and disclosure**: self-hosting adds no third party, so the registry rows are `self-hosted`; whether the
   guardian and adult disclosure text changes is the owner's (FAM-D11).
5. Hosting, region and who pays for the VM (PLT-Q5, PLT-Q16, PLT-Q17); the tutor's voice and name (VOX-Q3).
