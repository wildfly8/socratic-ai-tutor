# Voice platform comparison for the Socratic AI Tutor

> **Update 2026-12-05**: the owner asked for a free, open source stack; it is chosen in [voice-stack-decision.md](./voice-stack-decision.md) (VOX-D26). This note stays as the research behind it.

**Status**: research note for the owner's decision, written 2026-12-03 (Pacific). Nothing here is decided and no code changes with
it. It answers decision 3 of `docs/socratic-pivot-2026-12-03.md` ("compare LiveKit with Zoom, Google Meet and Teams before
choosing") and open question 1 there.

**Scope of the use**: one learner (teenager or adult, English) talks by voice with the AI tutor, one-on-one. The tutor joins as a
programmatic participant: it receives the learner's microphone audio and speaks back. Voice only, no video ingestion. The rest of
the product (the talk screen in `web/`, the voice ports of `specs/006-voice`) stays.

**How the research was done, and what could not be verified.** Search results and a few pages were read on 2026-12-03. The session's
network allowed GitHub and web search but **not** the vendors' own pricing and documentation hosts (`livekit.io`, `livekit.com`,
`docs.livekit.io` did not resolve). So every price, limit and policy below comes from search-result summaries of the vendors'
pages, from vendor forums or from third-party articles, and is marked as such. Treat every number as **to be confirmed on the
vendor's live page before a decision**. Where something was not found, it says "not verified"; no price or limit was filled in
from memory.

## 1. Summary and recommendation

**Recommendation: LiveKit (Apache-2.0 server and Agents framework), used as the transport and agent runtime only, behind the
repo's existing voice ports; self-hosted or on LiveKit Cloud's free Build plan for development and the first pilot, with the
current WebSocket path kept as the fallback and baseline. Do not build the voice path on Zoom, Google Meet or Microsoft Teams.**

Reasons:

1. **The three meeting products are the wrong shape for this use.** Zoom, Meet and Teams are meeting products whose bot or
   media APIs are built to *observe or join meetings that humans host*. The learner would have to use the vendor's client (not
   the repo's talk screen), would usually need a vendor account or meeting link, and the tutor would be a bot guest in someone's
   meeting. The programmatic routes are restricted:
   - **Google Meet Media API is being shut down**: Google's release notes say the endpoints are permanently turned off on
     **2027-01-15**, and during the preview every participant had to be enrolled in the Developer Preview Program
     ([release notes](https://developers.google.com/meet/docs/release-notes), [Media API overview](https://developers.google.com/meet/media-api/guides/overview)).
     It is not a viable base for new work.
   - **Zoom** steers bots to Realtime Media Streams (RTMS), sold per minute through a Developer Pack and, per forum reports,
     slow to activate; a forum post quotes Zoom's Linux Meeting SDK policy as "for human use cases, does not support bots or AI
     notetakers" ([RTMS pricing thread](https://devforum.zoom.us/t/rtms-developer-pack-pricing-for-business-account/144203),
     [Linux SDK thread](https://devforum.zoom.us/t/pricing-feasibility-validation-rtms-vs-linux-sdk-for-external-meeting-capture/141332)).
     RTMS is built to *receive* meeting media; whether it supports the bot *speaking back* in real time was not verified.
   - **Teams** real-time media bots need C#/.NET on **Windows Server in Azure**, with a public IP per VM, i.e. an Azure
     dependency and a heavy operational burden ([Microsoft Learn](https://learn.microsoft.com/en-us/microsoftteams/platform/bots/calls-and-meetings/requirements-considerations-application-hosted-media-bots)).
2. **LiveKit is built for exactly this**: an open-source WebRTC server plus an agents framework in which the AI joins a room as
   a participant, with browser, mobile and server SDKs, semantic turn detection and plugins for many STT, TTS and LLM providers
   ([agents README](https://github.com/livekit/agents), [server licence](https://github.com/livekit/livekit)).
3. **Privacy and control**: it can be fully self-hosted (the audio never has to touch a vendor), the cloud product offers a
   chosen data region, observability that can be switched off, and a documented SOC 2 Type II and GDPR posture (search summary of
   [LiveKit's security and data-residency pages](https://docs.livekit.io/deploy/admin/regions/data-residency.md); not read directly).
4. **It carries audio only; it does not transcribe or speak.** The Azure speech API's job (STT and TTS) must be replaced by
   other providers anyway (open question 4 of the pivot note). LiveKit does not lock that choice: open-source models or hosted APIs plug in.
5. **It fits the existing architecture** (section 5): the gateway keeps its ports; only the transport adapter and the two speech
   adapters change.

**Runner-up and fallback**: a plain browser WebSocket (or the Pipecat framework, BSD-2) with open-source speech models. It is
what `specs/006-voice` already built (VOX-D1) and has the least vendor surface, but the team owns turn-taking, echo handling,
reconnection and scaling. **Daily** is the closest hosted alternative (Pipecat's recommended production transport) but is a hosted
proprietary service; **Jitsi** is open source but is a meeting product whose bot story is weak.

**Caveats that could change the recommendation**: (a) the cost of LiveKit Cloud beyond the free tier was only seen in secondary
sources; (b) if the first release includes minors (13 to 17, with a guardian's consent), no hosted voice vendor should receive their audio
until counsel has reviewed the processor terms (the free tier is not a compliance answer); (c) a real latency measurement has not been made.

## 2. Comparison table

Legend: `n/v` = not verified. `$` figures are as reported by the cited source on 2026-12-03 and must be confirmed.

| Criterion | LiveKit (server + Agents) | Zoom | Google Meet | Microsoft Teams | Jitsi | Daily (+ Pipecat) | Plain WebSocket / WebRTC + open models |
|---|---|---|---|---|---|---|---|
| Fit for 1:1 learner and AI tutor | Designed for it (agent joins a room) | Meeting bot via RTMS or Meeting SDK | Media API shutting down | Calls/meeting bot | Meeting product | Designed for it | Yes (already built) |
| Programmatic bot participant | Yes: Agents SDK (Python; Node in a separate repo) | RTMS (receive media); Linux SDK needs host/recording permission; bot policy limited. Speak-back path n/v | Media API off 2027-01-15; add-ons are in-meeting apps, not bots | Yes, but .NET on Windows Server (Azure) | Possible by joining as a client; no first-class agent framework found | Yes: Daily transport in Pipecat | Yes: your own server |
| Speech-to-text and text-to-speech included | No (transport; plugins; optional LiveKit Inference billed credits) | RTMS has an optional transcription tier (per forum) | No (Meet has captions, not an API for this) | No (Azure Speech is the natural fit) | JaaS has a paid transcription rate (secondary source) | No (plugins; Pipecat Cloud can bundle vendors) | You choose (Whisper, Moonshine, Kokoro, ...) |
| Licence | Server Apache-2.0; Agents Apache-2.0; turn-detection models under a separate LiveKit Model License | Proprietary | Proprietary | Proprietary (SDK libraries) | Apache-2.0 (secondary source, not confirmed at source) | Daily service proprietary; Pipecat BSD-2 | Your own code; model licences vary |
| Self-hosting | Yes, whole stack | No | No | Bot only, in Azure | Yes | No (Pipecat itself yes) | Yes |
| Free tier or cost (reported) | Build plan: 1,000 agent-session minutes per month, hard cap, 5 concurrent agent sessions, no card; paid Ship plan lists 5,000 min then $0.01 per min (search summary and secondary sources) | RTMS: Developer Pack, per-minute; one forum quote $0.01 per meeting streaming minute (unconfirmed) | n/v (API ending) | n/v; Azure compute for Windows VMs | JaaS: free developer package of 25 monthly active users, from $0.35 per user, recording $0.01 per min (secondary) | 10,000 free minutes per month reported; audio-only about $0.0099 per participant-minute (secondary) | Server costs only; STT/TTS per provider |
| Data residency and retention | Project data region fixed at creation (US, EU Frankfurt documented); observability off per project; self-hosting removes the question | Zoom data centres; RTMS terms n/v | Google Workspace region; n/v for this API | Microsoft region, in Azure | Self-hosted: yours | Daily regions n/v | Yours |
| Recording and retention controls | Egress and observability are opt-in; cloud observability keeps transcripts and audio 30 days per one LiveKit post (confirm in the terms) | Meeting recording prompts cannot be bypassed (forum) | Media API requires all participants enrolled | Policy-based recording | Opt-in | Opt-in recording; HIPAA add-on reported (secondary) | None unless you add it |
| Children's data posture | Self-host or vendor DPA; BAA only on top plans (HIPAA, US) | Consumer vendor; not designed for children's AI | Same | Same | Self-host | Vendor DPA n/v | Best control, most work |
| Learner uses the repo's talk screen (`web/` React) | Yes: LiveKit JS client SDK inside the React page | No: Zoom client or Zoom Web SDK in a meeting | No | No (Teams client or embedded meeting) | Partly: iframe or lib-jitsi-meet | Yes: Daily JS SDK | Yes (already) |
| Client SDKs (web and mobile) | Web, iOS, Android, Flutter, React Native, Unity (from LiveKit's docs; n/v this session) | Meeting SDK, Video SDK (paid) | Add-ons SDK (in-meeting) | Teams JS / ACS (separate product) | Web, mobile | Web, mobile | Browser only (tablet browser) |
| Turn-taking and barge-in | Built-in semantic turn detection and interruption handling | You build it on raw audio | You build it | You build it | You build it | Pipecat provides VAD and interruption | You build it (already built: endpointer, VOX-D14) |
| Vendor lock-in | Low (open protocol, self-hostable; Agents API is LiveKit-specific) | High | High | High (Azure) | Low | Medium | None |
| Operational burden, small team | Self-host: medium (media servers, TURN, scaling). Cloud: low | High (account entitlements, review) | Blocked | High (Windows VMs, public IPs) | Medium to high | Low | Medium (own scaling) |
| Main risk | Cloud costs and hard cap; self-host operations; separate licence on turn models | Bot policy and entitlement friction; no speak-back verified | Shut down 2027-01-15 | Heavy, Azure-bound | Weak agent story | Hosted lock-in; Pipecat tied to Daily's priorities | Team owns reliability and echo |

## 3. Per-platform notes

### 3.1 LiveKit

- **What it is.** An open-source WebRTC media server (Apache-2.0: [livekit/livekit](https://github.com/livekit/livekit)) plus the
  Agents framework ([livekit/agents](https://github.com/livekit/agents)). In Agents, an `AgentServer` launches an agent per
  session; the entrypoint (`@server.rtc_session()`) calls `session.start(agent=..., room=ctx.room)` to join the room as a
  participant. The README lists the Apache-2.0 framework and a separate LiveKit Model License for the turn-detection models
  (read, GitHub). Python is the primary SDK; Node.js is a separate repository.
- **Speech.** Transport only. The framework mixes and matches STT, LLM, TTS and realtime plugins (README examples: Deepgram,
  Cartesia, OpenAI, Google). A plugin for Azure Speech or an open-source model can be written or may exist; this session did not
  confirm which plugins exist for self-hosted models (confirm in the docs).
- **Self-hosting.** The README says the whole stack, including the server, can run on your own machines; agents connect to Cloud or
  self-hosted with `LIVEKIT_URL`, `LIVEKIT_API_KEY` and `LIVEKIT_API_SECRET`. Self-hosting still means TURN, TLS, scaling and
  monitoring (operational burden is real; not measured here).
- **Cost (search summary, [pricing and quotas](https://docs.livekit.io/home/cloud/pricing/), [quotas](https://docs.livekit.io/cloud/quotas-and-limits)).**
  Free Build plan: 1,000 agent session minutes per month, documented as a hard cap, up to 5 concurrent agent sessions, up to
  20 seconds' cold start for a deployed agent after idle, some Inference credits (a third party says $2.50; unconfirmed).
  Ship plan: 5,000 included minutes, then $0.01 per minute (as summarised). One third-party blog claims 5,000 WebRTC minutes on
  Build, which LiveKit's pages did not confirm. **Not verified**: prices of the Scale plan, bandwidth, and whether self-hosted agents
  count against the free allowance (a self-hosted server would not).
  For scale: 1,000 minutes is about 33 one-hour sessions per month; enough for development and a small pilot, not for a cohort.
- **Privacy ([security overview](https://livekit.com/security/overview), [data residency](https://docs.livekit.io/deploy/admin/regions/data-residency.md),
  [HIPAA](https://docs.livekit.io/deploy/admin/hipaa.md), [PII redaction](https://docs.livekit.io/testing/observability/pii-redaction/), [zero retention post](https://livekit.com/blog/how-we-handle-zero-data-retention-in-livekit)).**
  Search summaries say: a project's data region is chosen at creation and cannot change; agent observability (traces, logs,
  transcripts and session audio) is stored in that region and can be disabled per project; one post says transcripts and audio
  are kept 30 days; PII redaction exists on Cloud only; SOC 2 Type II, GDPR, CCPA and the EU-US Data Privacy Framework are listed; a
  HIPAA BAA is for Scale and Enterprise only. Community threads say regions outside the US and EU should turn observability
  off. None of these pages was read directly.
- **Children.** Nothing found about a children's-data addendum. Ask LiveKit (or self-host) before any minor's audio touches Cloud.
- **Fit with this repo.** The React talk screen would use the LiveKit JS client SDK instead of the raw WebSocket; audio echo
  cancellation and noise suppression are standard WebRTC features in the browser (not verified in LiveKit's docs this session).

### 3.2 Zoom

- **Routes.** (1) Realtime Media Streams (RTMS): usage-based, per-minute, bought as a Developer Pack; community posts report
  activation delays and a 30-day trial in 2026; one forum answer quotes $0.01 per meeting streaming minute without transcription
  (unconfirmed) ([Zoom RTMS page](https://www.zoom.com/ja/realtime-media-streams/), [pricing thread](https://devforum.zoom.us/t/rtms-developer-pack-pricing-for-business-account/144203),
  [self-service purchasing](https://devforum.zoom.us/t/rtms-self-service-purchasing-is-now-available/144524)). (2) Meeting SDK on
  Linux (headless bot): needs host, co-host or recording permission or a host-provided recording token; the consent prompt cannot be
  skipped; a forum quote says Zoom's usage policy says the Linux SDK does not support bots or AI notetakers
  ([thread](https://devforum.zoom.us/t/enable-raw-data-entitlement-for-meeting-sdk-linux/145544),
  [thread](https://devforum.zoom.us/t/linux-meeting-sdk-any-way-for-bot-to-join-meeting-and-get-audio-without-recording-prompt/105202)).
- **For this use.** The tutor would have to be a meeting participant that speaks into a Zoom meeting; the learner would use
  Zoom. RTMS is described as giving developers meeting data; **whether a bot can send audio into the meeting through RTMS was not
  verified**. Zoom's own pages could not be read; the rules above are from forum posts and must be checked against Zoom's developer
  policy. Licence: proprietary. Not recommended.

### 3.3 Google Meet

- **Status.** The Meet Media API (real-time audio and video from conferences) is being wound down: endpoints off on **2027-01-15**,
  existing Developer Preview members keep staging access until then, and the audio scope is "restricted" with every conference
  participant required to be enrolled in the preview
  ([release notes](https://developers.google.com/meet/docs/release-notes), [overview](https://developers.google.com/meet/media-api/guides/overview)).
  No generally available replacement for real-time audio was found.
- **Add-ons.** The Meet add-ons SDK embeds an app in a call (and the Co-Doing API syncs data between participants) but does not give a
  server bot the audio; the Live Sharing Early Access Program was reported closed to new signups ([add-ons](https://developers.google.com/meet/add-ons),
  [co-doing](https://developers.google.com/workspace/meet/add-ons/guides/use-CoDoingAPI)). Not recommended.

### 3.4 Microsoft Teams

- A bot with real-time media (application-hosted media) must be written in C# with the Graph communications media library, run on
  Windows Server in Azure in production, each VM with a public IP; a call is pinned to the VM that accepted it; Microsoft says it needs
  more compute and bandwidth than messaging bots ([Microsoft Learn](https://learn.microsoft.com/en-us/microsoftteams/platform/bots/calls-and-meetings/requirements-considerations-application-hosted-media-bots)).
  Pages disagree on .NET Core support; check the current page. Permissions such as `Calls.AccessMedia.All` are reported by a
  third party and need admin consent in the learner's tenant (an external learner with a personal account was **not verified** to
  be supported at all).
- It also pulls in Azure, which the owner has just dropped for speech. Not recommended.

### 3.4a Why the three meeting products are excluded even if the bot works

A learner joining a tutoring conversation would need a Zoom, Google or Microsoft account or meeting link, would be subject to
that vendor's recording indicators and consent prompts, and would see the vendor's interface rather than the product's
(character, states, microphone indicator). The web portal and talk screen of this repo could not run inside any of them as they are.

### 3.5 Jitsi (open source)

- Open source (Apache-2.0 per secondary sources; check the repository), self-hostable. 8x8's Jitsi as a Service (JaaS) advertises
  a free developer package of up to 25 monthly active users and from $0.35 per active user (8x8's page per search summary);
  recording $0.01 per minute and transcription $0.06 per minute come from secondary sources; the public meet.jit.si service is
  reported as limited to API-integration testing, not production ([8x8 video APIs](https://www.8x8.com/products/apis/video)).
- A blog post of November 2026 claims a Jitsi release added voice agents; **no confirmation from Jitsi** was found. Jitsi is a
  meeting product first; for a programmatic bot you would write a headless client or use Jibri-style tooling. Reasonable only if
  the owner wants a Jitsi-based meeting product; otherwise LiveKit is the better-supported route for agents.

### 3.6 Daily (with Pipecat)

- Daily's pricing page lists 10,000 free minutes per month for the Video SDK and offers a start for Pipecat Cloud with free minutes;
  third parties report $0.004 per participant-minute for video and audio and $0.0099 audio-only, a $500 per month healthcare
  add-on for HIPAA/BAA, and an older figure of $0.02 per participant-minute for the bundled bot platform. All are secondary and
  possibly stale ([Daily pricing](https://www.daily.co/pricing), [Video SDK pricing](https://www.daily.co/pricing/video-sdk/)).
- **Pipecat** (Python, BSD-2) is the open-source framework that Daily's team leads; it is transport-agnostic (Daily WebRTC, LiveKit,
  WebSocket, local) ([Pipecat intro](https://docs.pipecat.ai/getting-started/introduction), [choosing a transport](https://docs.pipecat.ai/client/concepts/choosing-a-transport)).
  Pipecat docs recommend Daily for production; LiveKit says Daily's transport gets first-class support from the core contributors
  (LiveKit's view). **Note:** `specs/006-voice` already names Pipecat for the gateway pipeline (VOX-D15, plan: Pipecat and Silero
  adapters not built), so Pipecat is an option behind the *same* ports with LiveKit or Daily or a WebSocket as its transport.
- Risk: hosted and proprietary transport, data-region and children's-data terms not verified.

### 3.7 Plain browser WebSocket or WebRTC with open-source speech models

- What exists today: the browser captures microphone audio with echo cancellation, a WebSocket carries 16 kHz mono audio, the
  gateway has an endpointer and an energy detector (`web/src/audio`, `src/socratic_ai_tutor/voice`, VOX-D1, VOX-D14).
- Open-source models seen in search results (licences as reported, confirm at each model card): Whisper (MIT; not natively
  streaming), NVIDIA Nemotron Speech ASR (NVIDIA permissive open-model licence; streaming), Parakeet TDT (CC-BY-4.0), Moonshine
  (MIT for English per one source; streaming, on-device), Kokoro-82M TTS (Apache-2.0 code and weights), Piper TTS (reported as
  GPL-3.0-or-later now, original repository MIT; each voice has its own terms) ([Kokoro](https://huggingface.co/hexgrad/Kokoro-82M),
  [NVIDIA open models with Daily](https://www.daily.co/blog/building-voice-agents-with-nvidia-open-models/),
  [comparison](https://www.marktechpost.com/2026/07/23/best-open-speech-recognition-asr-models-in-2026-wer-languages-latency-and-license-compared/)).
  Latency, accuracy on teen and adult accented English, and GPU needs were **not measured**.
- Strength: no audio leaves the owner's machines; no vendor terms. Weakness: the team owns turn-taking, echo cancellation on speaker
  playback, jitter, NAT traversal if WebRTC is needed, and GPU hosting.

## 4. Privacy and law notes (not legal advice)

- **Minors.** The US amended COPPA Rule treats a child's voice recording as personal information; the effective date was 2025-06-23 and
  most operators had to comply by 2026-04-22; there is a narrow exception for audio used only to respond to a child's request, with
  disclosure of use and deletion ([Federal Register](https://www.federalregister.gov/documents/2025/04/22/2025-05904/childrens-online-privacy-protection-rule),
  [Latham summary](https://www.lw.com/en/insights/2025/05/ftc-publishes-updates-to-coppa-rule)). COPPA covers under 13, which this product does not serve; the first release's age range is
  open (pivot note, question 2), and other jurisdictions apply their own ages. Legal review is already required before any real
  learner (pivot note, decision 4).
- **Processors.** Whichever transport and speech vendors are used are processors of the learner's voice; the consent flow of
  `004-family` must disclose them (FAM-P2, FAM-D11) and the owner must approve any change to that disclosure (AGENTS.md).
- **No audio retention by default.** For every candidate, switch recording, egress and observability off, and prefer the null audio store
  of `006-voice` (VOX-I3). For LiveKit Cloud, confirm in writing whether session audio and transcripts are kept when observability is
  off.
- **Synthetic learners only** in tests, as AGENTS.md requires.

## 5. Architecture behind this repo's voice ports (LiveKit, as recommended)

Existing ports (`src/socratic_ai_tutor/voice/application/ports.py`): `Recognizer`, `Synthesizer`, `TabletTransport`/`TabletPort`,
`TutoringChannel`, `Vad`, `AudioSink`, `PermitSource`. The `VoiceConnection` aggregate (one learner, in memory, fenced by the
session's epoch) and the endpointer are domain code and do not change. Note: the repo is mid-pivot (classroom code and the room
aggregate are being removed), and the names of the ports and of "tablet" may change; the shape below is what matters.

```
Learner's browser (web/ React talk screen)
   | microphone (WebRTC, echo cancellation)   ^ tutor voice
   v                                          |
LiveKit server (self-hosted or Cloud; one room per session, two participants)
   |  audio track in                          ^ audio track out
   v                                          |
Voice gateway = LiveKit agent worker (Python; keeps VoiceConnection, endpointer, redaction, fencing)
   |-- TabletTransport adapter: LiveKit room (replaces the WebSocket transport; the WebSocket stays as fallback)
   |-- Recognizer adapter: open-source or hosted English STT   (replaces Azure recognition)
   |-- Synthesizer adapter: open-source or hosted TTS          (replaces Azure synthesis)
   |-- PermitSource: 004-family gate token for each processor call (unchanged)
   '-- TutoringChannel: 001-tutoring (final transcript in, speak message out; unchanged)
```

Rules that carry over unchanged: one outbound stream, the hash check on every speak message, barge-in stops synthesis, delivery
at least once with the epoch, fencing closes the room, audio is written only with the `audio` scope, the room token the learner receives is issued
by the product's backend only after the consent gate says yes, is audio-only (publish microphone, subscribe to the tutor's
audio; no camera) and short-lived. Keep the platform's own turn detection **off or as advice only** at first, so the tested
endpointer of `006-voice` stays authoritative (an owner choice: see questions).

Per candidate, what would change: Daily would be the same shape with the Daily transport; Zoom, Meet and Teams would need a bot
service in the vendor's runtime (Windows .NET for Teams) outside the Python gateway and a vendor client for the learner, which breaks
the talk screen; plain WebSocket is the current shape with only the speech adapters swapped.

## 6. Migration steps from the Azure adapter

The pivot has already removed or is removing `voice.adapters.azure_speech` (the file was still present in the tree when this note
was written; the spec said Azure Korea Central was VOX-D13). Steps, in order, each with its own spec-first change:

1. Record the decision in `specs/006-voice` (History, Current model, plan, tasks): a new decision superseding VOX-D13 and VOX-D1's
   WebSocket-only choice if LiveKit is chosen; update `004-family` processor entries (names, regions, purpose).
2. Keep the ports; confirm the contracts with fakes: a `Recognizer` and `Synthesizer` fake, an in-memory `TabletTransport`.
3. Add a **speech bake-off** for English, teen and adult speakers, synthetic voices only: two or three STT candidates and two TTS
   candidates (one open-source, one hosted), measured for word error, final-transcript latency (target: FR-VOX-8, 250 ms after end
   of speech) and first-audio latency (200 ms). The numbers decide the providers (not this note).
4. Build the recognition and synthesis adapters behind the ports, each registered as a processor with a permit per call.
5. Stand up a LiveKit server (a dev container first), write the agent worker around the existing gateway core, and the browser
   LiveKit client in `web/` behind the same screen reducer (the reducer's states and tests stay; the transport module is replaced).
6. Run the voice tier T3 golden scenarios against the new path with synthetic learners; measure end-to-end turn latency and echo or
   barge-in behaviour on real browsers, headphones and laptop speakers.
7. Decide hosting (self-host or Cloud) with the privacy findings of section 4; only then any real learner, after legal review.
8. Remove the Azure adapter, its credentials and the Korea-specific recognition code, as the pivot note directs; update the
   status and the licence gate (new dependencies' licences: LiveKit SDK, models).

## 7. Open questions for the owner

1. **"Lumi".** The owner's wording named a platform called "Lumi". I could not match "Lumi" to any voice, audio or video platform (searches
   for LiveKit, Zoom, Meet, Teams, Jitsi, Daily and the open-source stack turned up nothing of that name). It may be a different
   spelling, an internal name, or the tutor persona rather than a platform. Candidates in this note: **LiveKit** (open source, free
   Cloud tier), **Jitsi** (open source), **Daily** (hosted, with Pipecat), **Zoom**, **Google Meet**, **Microsoft Teams** and a plain
   browser WebSocket/WebRTC path with open-source speech models. Which did you mean, or is there a link?
2. **Hosting.** Self-host LiveKit (more work, no vendor sees audio) or LiveKit Cloud (free Build plan, a hard monthly cap, vendor
   terms), and who pays beyond the free tier?
3. **Minors.** Is the first release adults only, or also teenagers 13 to 17 with a guardian's consent? A hosted vendor for
   minors' audio needs counsel first (no child under 13 is served).
4. **Speech providers.** Open-source (Whisper family, Nemotron, Moonshine, Kokoro) on your own GPU or CPU, or hosted APIs? Is a
   GPU budget available?
5. **Turn detection.** Keep the repo's own endpointer (and tap-to-talk) as authority, or adopt LiveKit's semantic turn detector
   (separate model licence)?
6. **Latency target and acceptance.** What end-to-end turn latency is acceptable for a Socratic dialogue (more thinking time
   than a phone agent)? This sets the STT/TTS choice.
7. **Recording.** Confirm no audio or transcript retention at the transport or vendor layer in the pilot, including vendor
   observability.
8. **Scope of the browser client.** Laptop browsers only, or tablets and phones too (affects client SDK needs)?
9. **Pipecat or LiveKit Agents** as the pipeline framework behind the ports (`006-voice` already names Pipecat; LiveKit Agents is
   the native choice for LiveKit)?

## 8. What was not verified

- Live pricing and limits of every vendor (the vendors' own pricing pages could not be read; figures are from search summaries
  and third parties).
- LiveKit's list of STT and TTS plugins and the Azure plugin; LiveKit client SDK list, latency and echo-cancellation behaviour.
- Whether Zoom RTMS lets a bot speak into a meeting; Zoom's current developer policy and terms; Teams support for external guests.
- Jitsi's licence at the source and the claim of an agent feature; Daily's data regions and children's-data terms.
- Licences of the open-source speech models beyond the search summaries; their accuracy for English teen and adult speech.
- Any legal conclusion about children's data; this note is not legal advice.

## Sources

[LiveKit server](https://github.com/livekit/livekit) · [LiveKit Agents](https://github.com/livekit/agents) ·
[LiveKit pricing](https://docs.livekit.io/home/cloud/pricing/) · [LiveKit quotas](https://docs.livekit.io/cloud/quotas-and-limits) ·
[LiveKit data residency](https://docs.livekit.io/deploy/admin/regions/data-residency.md) · [LiveKit HIPAA](https://docs.livekit.io/deploy/admin/hipaa.md) ·
[LiveKit security](https://livekit.com/security/overview) · [Zoom RTMS](https://www.zoom.com/ja/realtime-media-streams/) ·
[Zoom forum: RTMS pricing](https://devforum.zoom.us/t/rtms-developer-pack-pricing-for-business-account/144203) ·
[Zoom forum: Linux SDK](https://devforum.zoom.us/t/enable-raw-data-entitlement-for-meeting-sdk-linux/145544) ·
[Meet release notes](https://developers.google.com/meet/docs/release-notes) · [Meet Media API](https://developers.google.com/meet/media-api/guides/overview) ·
[Teams application-hosted media bots](https://learn.microsoft.com/en-us/microsoftteams/platform/bots/calls-and-meetings/requirements-considerations-application-hosted-media-bots) ·
[8x8 video APIs (JaaS)](https://www.8x8.com/products/apis/video) · [Daily pricing](https://www.daily.co/pricing) ·
[Pipecat](https://docs.pipecat.ai/getting-started/introduction) · [Pipecat transports](https://docs.pipecat.ai/client/concepts/choosing-a-transport) ·
[Kokoro-82M](https://huggingface.co/hexgrad/Kokoro-82M) · [COPPA final rule](https://www.federalregister.gov/documents/2025/04/22/2025-05904/childrens-online-privacy-protection-rule)
