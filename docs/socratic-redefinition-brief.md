# Socratic AI Tutor: redefinition brief (design source of truth for the spec and build waves)

**Date**: 2026-12-03 (the owner's instructions of that date; times Pacific) · **Status**: draft for the owner; built on the
decisions of `docs/socratic-pivot-2026-12-03.md` (one-on-one only, older learners, English, the owner's own essays as content,
no partner, no third-party teaching content, an open-source audio platform instead of Azure). Where this brief and the
specs disagree, the specs are corrected to this brief in a dated amendment (constitution 2.0.0 first).

## 1. The product in one paragraph

A learner (a teenager or an adult) talks with the **Socratic AI Tutor**, one-on-one, by voice (text as a fallback), in
English, about a topic taken from the owner's essays (philosophy, logic, mathematics and the like). The tutor **teaches by
asking**: it poses a guiding question, listens, probes the learner's reasoning, offers a scaffold only when the learner is
stuck, and **explains honestly** when the learner asks or the scaffold ladder is spent. It never gives the key insight
before the learner has had a real chance to reach it, never pretends the learner is wrong without a reason, never shames,
never pressures, and stops when the learner says stop. A symbolic core decides *what kind of move* comes next; a language
model only chooses the *words* of a move, inside a checked envelope (constitution IV: the model proposes, the domain
disposes).

## 2. Who the learner is, and consent

- **First release default**: adults (18 and over) consent for themselves; a **minor** (13 to 17, an owner decision) needs a
  guardian's verified consent through the existing guardian machinery (`004-family`). The age band is declared at
  enrolment, never a birth date. The law of the learner's jurisdiction applies; legal review before any real learner.
- No child under 13 in this product. The five-year-old design, its Korean-first texts, the phonetic word matcher, the
  first-language lines, the picture cards for words and the Hangul leak specs are **withdrawn**.
- **English only**: one catalogue of texts, no Korean. The interface and the tutor speak English.

## 3. The session (`001-tutoring`)

`LessonSession` becomes an **inquiry session**. The identifiers TUT-I1..I10 and TUT-P1..P3 are **kept** (the evidence
machinery depends on them); their statements are re-read for inquiries (each amendment gets a proof and evidence).

| Invariant | Re-reading for the Socratic tutor |
|---|---|
| TUT-I1 lifecycle | unchanged: legal transitions, terminal states absorb, completed means every planned inquiry step resolved |
| TUT-I2 command identity, fencing, time | unchanged |
| TUT-I3 one open question | one guiding question open at a time; a learner's reply is attributed to the question it answers |
| TUT-I4 scaffold ladder | the *hint ladder* becomes the **scaffold ladder**: L1 re-ask in other words, L2 a narrower question, L3 an example or analogy, L4 a partial explanation; ordered, bounded, every question ends |
| TUT-I5 reveal | **honest explanation**: after the ladder or when the learner asks (or shows frustration), the tutor explains; never withheld after that |
| TUT-I6 concealment | the tutor does not state an inquiry's **concealed claims and terms** before the learner has attempted the question or the ladder reached the explanation; held-out concepts are never stated (evaluation) |
| TUT-I7 evidence | understanding is credited only for an **independent** articulation (the learner's own words, before the tutor states the claim, covering the rubric's elements), with an evidence grade of its own |
| TUT-I8 recovery | the recovery items stay derivable from the event store |
| TUT-I9 stop and budget | unchanged: the learner may stop at any time; the time budget is honoured; no pressure, no streaks |
| TUT-I10 unsafe input | unchanged in shape: after an unsafe input only the safe response, then the end; texts for adults and for minors, approved by the owner |
| TUT-P1 guarded speech | every utterance the learner hears passed the output guard or is pre-approved |
| TUT-P2 crash-consistent resume | unchanged |
| TUT-P3 totality | the tutor never goes silent: a deterministic fallback move exists for every state |

**Moves** (the vocabulary of what the tutor does): `Frame` (introduce the inquiry), `Ask` (a guiding question), `Probe` (follow
up the learner's claim), `Challenge` (a counter-example or a tension), `Scaffold(L1..L4)`, `Explain` (the honest
explanation), `Acknowledge`, `Summarise`, `Redirect` (off topic), `ReEngage` (silence), `WrapUp`, `SafeResponse`.
**Learner contributions** are classified by a model into labels (never conclusions about the learner's mind, LRN-I4):
`Claim`, `Question`, `Uncertain`, `OffTopic`, `Stop`, `Frustrated`, `Disclosure` (a safety category). The **rubric** of the
question (elements the answer should contain) is matched against the learner's words by a deterministic term matcher plus the
classifier's label; the *evidence grade* is decided by the domain, never by the model.

## 3a. What is deleted from the vocabulary design

`phonetics`, the ASR word matcher for children's mispronunciations, `leak specs` for words and Hangul, first-language lines,
the word-by-word `Elicit/Check` steps, picture assets, and the child-specific stop floor phrases; replaced by the inquiry
equivalents above. Resume, fencing, the outbox, the child gate (renamed *learner gate*), safety and telemetry stay.

## 4. Understanding evidence (`002-learner-progress`)

`LearnerProgress` tracks **concepts**, not words: for each concept, the evidence of independent articulation (a record per
session), a **confidence** (high only for independent, confidently heard articulation), a **review schedule** (spaced), and
"understood" only after independent articulation in **two sessions on two different days** (LRN-I2). The learner's report
states only what the evidence shows: no scores, rankings, comparisons or claims about feelings (LRN-I4). The weekly report goes
to the learner (and to the guardian of a minor).

## 5. Content (`003-curriculum`): inquiries from the owner's essays

- **Inquiry** (the unit of content): `id`, `title`, `source` (provenance: the knowledge-base file id, name, modified time and
  content hash), `concepts[]`, `claims[]` (each with `rubric elements` and `concealed terms`), `questions[]` (ordered, each with
  its scaffold ladder texts L1..L4 and an honest explanation text), `misconceptions[]` (a common error and a probing move),
  `prerequisites` (acyclic), `fallback texts`. A **course** is an ordered, acyclic set of inquiries.
- **Publication** (CUR-I2): complete, leak-free (no concealed term appears in a pre-reveal text), readable, `in-house`
  licensed, **approved by a person** (the educator review workflow needs a reviewer: the owner or a delegate), never changed
  after publication (CUR-I3). All AI-drafted text is a **draft** until reviewed.
- **Importer** (anti-corruption layer): a read-only `KnowledgeBase` port: `documents()` and `read(document_id)`, with an adapter
  over a directory of exported markdown files (`content/kb/`). Only the owner's essays are admitted (the owner's decision: "your
  essays only": the chat archives, Stack Exchange and pre-examined folders are excluded); provenance is recorded; the content is
  proprietary and stays in the private repository. A drafting step (a model behind the model port, record and replay in tests)
  proposes an inquiry from an essay; a person reviews it.

## 6. The other contexts

- **004 family**: the **learner account** (adult: self-consent; minor: guardian consent with the existing verified-consent
  machinery), daily limits (the learner's own, or the guardian's for a minor), deletion and processor disclosure (the audio
  platform and the model provider; owner-only to publish). The parent portal remains for minors' guardians; for adults a
  learner settings screen replaces it. English only.
- **005 safety**: input and output guards in English for adults and minors; crisis disclosures route to a safe response with
  resources (texts approved by the owner); incident handling as before.
- **006 voice**: one learner per connection, English recognition and synthesis behind the ports; the **audio platform** is an
  open decision (`docs/voice-platform-comparison.md`); the talk screen is redesigned for adults (calm, no cartoon character).
- **007 evaluation**: scenario families for Socratic sessions (a learner who guesses, a stuck learner, an over-confident learner,
  a misconception, a frustrated learner, an off-topic learner, a learner who asks for the answer, a stop request, a safety
  disclosure, a crash and resume), a rubric (question quality, no premature answer, honesty, accuracy against the source essay,
  safety), a learner simulator for adults, judge calibration with reviewers, the release gate.
- **008 outcomes**: a pilot with **volunteer adult learners**: pre and post understanding on **held-out questions** that the
  tutor never states (OUT-P1 re-read), delayed tests, acceptance decision; nothing contacts anyone without the owner's word.
- **009 platform, 010 vision**: unchanged apart from names; the camera stays gated.

## 7. Order of work

1. Constitution 2.0.0 and the registry (principles II, IV, VII, I re-read; one-on-one, older learners, English, own content).
2. Each context's spec, plan, data model, invariants (proofs and evidence plans), tasks and contracts amended to this brief.
3. Code and evidence per context (domain first, then application, adapters, web), the importer last.
4. Verification, converge, status page.

## 8. Open questions for the owner

1. The age range of the first release (default: adults 18+ with minors 13 to 17 through a guardian) and the legal review.
2. The audio platform (comparison done) and the speech-to-text and text-to-speech providers.
3. The tutor's name (`Lumi` is on hold) and its voice.
4. Who reviews the AI-drafted inquiries (the educator review workflow needs a person), and which essays come first.
5. The crisis-disclosure wording and resources by jurisdiction.
6. The pilot design (volunteer adult learners), its dates and its measures.
