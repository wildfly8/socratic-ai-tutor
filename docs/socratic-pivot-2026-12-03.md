# Socratic AI Tutor: the owner's scope change of 2026-12-03

**Status**: decisions recorded from the owner's instructions of 2026-12-03 (Pacific); the work is in progress and tracked in
each context's `tasks.md`. This note supersedes `docs/group-facilitation-analysis.md` (classroom mode, withdrawn) and, where
they disagree, `docs/mvp-proposal.md` (written for the earlier product).

## 1. Decisions (the owner's words in quotes)

1. **Brand.** "delete 'Socratic AI Tutor' or any similar trade mark in all files in this repo and rename them as 'Socratic AI Tutor'
   brand". The product is the **Socratic AI Tutor**; the Python package becomes `socratic_ai_tutor`, environment variables
   `SOCRATIC_AI_TUTOR_*`, database roles `socratic_*`.
2. **One-on-one only.** "require only one-on-one tutoring mode for this platform app, no more classroom multi-student setting
   or voice app". The classroom facilitator program of 2026-12-02 is withdrawn in full: the context `011-facilitation`, rooms,
   multi-speaker attribution, the teacher console, class consent, class timers, group scenarios and the class pilot design are
   removed. The constitution returns to "one learner per session" (amendment 2.0.0).
3. **Voice platform.** The Azure speech adapter is dropped ("instead of previous Azure voice API"). The one-on-one voice runs on
   an open-source or free-tier audio/video platform behind the existing voice ports. The owner asked for a **comparison**
   of LiveKit with Zoom, Google Meet and Teams before choosing: `docs/voice-platform-comparison.md`. Until the owner
   chooses, the platform adapter is a port with fakes. ("Lumi" was named as that platform; no platform of that name could be
   found, so the name `Lumi` is not used in product copy until the owner clarifies; the tutor persona name is an open question.)
4. **Learners.** "Older learners, English": teenagers and adults learning through Socratic dialogue in English. The
   five-year-old, Korean-first vocabulary design is withdrawn. Consent keeps its machinery: an adult learner consents for
   themselves, a minor needs a guardian (age band declared; the law of the learner's jurisdiction applies; legal review before
   any real learner). Open question for the owner: the age range of the first release.
5. **Partner removed.** "Remove the partner": every reference to the former partner organisation (its families, teachers,
   curriculum drafts and source layer, distribution and revenue assumptions) is deleted. The vision partner (Nuance Lab)
   stays as a gated, benchmark-only partner; the camera gate stays closed.
6. **No MIT content.** "remove any MIT-content": the AI-literacy teaching materials of the MIT-originated programme and any
   other MIT-authored teaching content are removed. (MIT-licensed *software* dependencies are code, not teaching content, and
   stay; the licence gate keeps checking them.)
7. **Content.** "use my onto-kb MCP server based knowledge base as proprietary teaching content for now". Only the owner's own
   essays at the top of the knowledge base are used (the owner's choice: "Your essays only"); the chat archives, Stack Exchange
   and pre-examined folders are excluded. The knowledge base is read through a read-only importer behind an
   anti-corruption layer, with provenance on every item; the content is proprietary and never leaves the repository's
   private scope.

## 2. What this changes in the architecture

| Context | Change |
|---|---|
| Constitution | 2.0.0 (MAJOR: the product is redefined): Socratic dialogue for older learners, one-on-one only, English, own content; principle VII and the actors section restated; no classroom mode |
| 001 tutoring | The lesson becomes an **inquiry session**: guiding questions, scaffolding, an honest reveal, no answer-giving before the learner's attempt; vocabulary elicitation, phonetic matching of words, leak specs and first-language lines are replaced by claim/concept/question handling. Resume, fencing, stop and budget, safe response and totality keep their invariants |
| 002 progress | Mastery of words becomes evidence of understanding of concepts (independent, confident, spaced) |
| 003 curriculum | Content units are **inquiries** derived from the owner's essays (concepts, claims, guiding questions, misconceptions), reviewed and published; sources: the owner's knowledge base only |
| 004 family | Account and consent for the learner (self for adults, guardian for minors); the parent portal is reduced to what a minor's guardian needs |
| 005 safety | Guards for older learners in English; incident handling unchanged in shape |
| 006 voice | One learner per connection; English recognition; the platform adapter (to be chosen) replaces Azure; the talk screen stays |
| 007, 008 | Scenarios, rubric and pilot rewritten for Socratic sessions; held-out concepts replace held-out words |
| 009 platform | Room transport, class timers, the console, class scopes removed; the rest stays |
| 010 vision | Unchanged, gated |

## 3. Order of work

1. **Removals** (structural): the classroom program, the partner, MIT content, the Azure adapter.
2. **Rename** of the brand and the package, mechanically, after the removals.
3. **Redefinition**: constitution 2.0.0, then each context's spec, then code and evidence, per context, with the Invariant
   Evidence Standard; the knowledge-base importer last.
4. **Verification** on a frozen copy, converge, status page, and the owner's commit and push (each needs "commit then push").

## 4. Open questions for the owner

1. The voice platform (see the comparison) and who pays for a hosted tier.
2. The age range of the first release and the consent wording for minors.
3. The tutor's name (the name `Lumi` is on hold, see decision 3).
4. The speech-to-text and text-to-speech providers behind the platform (the platform carries audio; it does not transcribe).
5. Which of the owner's essays are the first inquiries, and who reviews them (the educator review workflow needs a person).
6. The repository's new name for the remote.
