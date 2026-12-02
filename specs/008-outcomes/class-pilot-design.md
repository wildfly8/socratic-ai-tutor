# Design: the facilitator-in-class pilot (a draft for the owner's decision, not a locked protocol)

**Spec**: [spec.md](./spec.md) · **Added**: 2026-12-02 (OUT-2026-12-02, proposed; OUT-D30 to OUT-D32) · **Status**: a design. It is not a protocol until the owner locks it (OUT-I1, owner-only).
It reaches no family and fixes no date, class, enrollment or price: those are the owner's (OUT-Q15 to OUT-Q17). All numbers below are proposals, ratified or replaced at the lock.

**What changed** (the owner's decision of 2026-12-02, `docs/group-facilitation-analysis.md`): the January product is Lumi as a facilitator in live classes. The home pilot of
[pilot-protocol.md](./pilot-protocol.md) tested a one-child tutor and **excluded** class exposure to the assessed words (OUT-D11) because the children also attend Ark Academy's classes. In
a class pilot that exposure is no longer a contaminant: **the class is the setting, and Lumi's facilitation of it is the intervention.** What the design must still keep is the contrast
(with Lumi against without) and the held-out discipline (OUT-P1).

## Question and hypotheses

**H1 (child level, primary).** For the words a class practises, a child who practised them in a class that Lumi facilitated gains more on the delayed receptive test than on the same kind of
words practised in the same class without Lumi. **H2 (class level, co-primary guardrail).** Lumi's facilitation does not worsen participation equity (turn equity, the Gini of attributed turns
over eligible children) and keeps the class on its plan. **H3 (safety and privacy, guardrail).** No privacy incident, no critical safety failure, no uncontrolled floor conflict with the
teacher. **H4 (the teacher, secondary).** Teachers' time on class management and their rating of the class's flow do not worsen. **H5 (families, secondary).** At least 70 % of invited guardians
grant `group_session` (the scope is theirs to grant, `004` FAM-D27).

## Design

- **Unit of assignment: the class (a cluster)**, because Lumi's facilitation reaches the whole room. **Within-class word crossover** keeps each class its own control: the class plan has two word
  sets, A and B (as OUT-D1); classes are randomized from a locked list in blocks of four classes (OUT-I3's rule with the class as the unit) so that in half the classes Lumi facilitates the
  activities for set A and the teacher teaches set B as usual, and in the other half the reverse; the teacher teaches both sets in every class. A word is then taught with Lumi in half the
  classes and without in the other half, and the contrast is within a class and within a child. (An alternative, a stepped-wedge by class with a teacher-only control period, is the owner's to
  prefer: OUT-Q15.)
- **Held-out.** In a class, the set Lumi must not touch is the **class's** held-out set: the other arm's words. A child enrolled in the home pilot as well has their own U (OUT-D1); the facilitator's
  plan excludes the union over the roster (OUT-P1, class extension), so a child's home held-out words never appear in a group activity. How a child may be in both pilots is OUT-Q16.
- **Assessments.** The feedback-free assessment of OUT-D2 (receptive and expressive) administered individually and by an assessor or the tablet, never by Lumi in the class; a pre-test, an
  immediate post-test and a delayed post-test 7 days after the last teaching of the assessed word **by Lumi or by the teacher** (the delay window of OUT-I4 counts both exposures, so the
  exposure index gains the class sessions, data-model.md).
- **Child-level outcomes.** Delayed receptive gain on A and on B and their difference (OUT-D4's endpoint) by a pre-registered mixed-effects model with a random intercept for the class and for the
  child (the cluster is accounted for, so the interval is honest); the expressive gain and the immediate gain secondary; attributed turns per child as an exposure measure, never a score.
- **Class-level outcomes.** On-plan ratio, turn equity (Gini over eligible children), time to re-anchor, teacher interventions and hand-backs (the long-horizon metrics of `007` EVL-D26, here
  from real classes), floor-yield and invitation latency p95 against the budget of `009`, a count of safety alerts and their resolution, attendance and return rate of classes.
- **Teacher and guardian measures.** A short teacher log and interview (what Lumi helped, what it disturbed; employment and consent questions are OUT-Q17), a guardian survey as in OUT-D12's
  spirit for the class (satisfaction, would continue). Willingness to pay stays measured by behaviour on Ark Academy's real offer, made only on the owner's word.
- **Power.** The number of classes, not children, limits the precision: with intraclass correlation ρ and m children per class the design effect is 1 + (m − 1)ρ; a class count is computed
  from a plausible ρ and the first pilot's variance once the owner states the classes available (OUT-Q15). No claim of power is made here.
- **Admission rule for a wider deployment** (proposed, parallel to OUT-D6): Lumi enters classes beyond the pilot only if the pre-registered thresholds hold: the child-level gain difference
  ≥ 10 points with a cluster-adjusted 95 % interval above 0; turn equity no worse than the class without Lumi; no privacy incident and no critical safety failure; floor-yield p95 and invitation
  latency within the budget; teacher-rated disruption not worse; at least 70 % guardian opt-in. This is the "pre-registered experiment shows incremental value with no privacy, safety or
  latency regression" that constitution VII (1.2.0) requires, with the capability benchmark of `007` EVL-D27 as the first gate.

## Ethics, data and what stays the owner's

Consent per child and for the classmates' notice (`004` FAM-Q13), the processor disclosure (FAM-Q12) and the teacher's place (FAM-Q14) come first; no real class, child, enrollment, date,
recording, partner data sharing or price is touched by this design. The home pilot's ethics rules (OUT-D8) apply: informed consent, assent, the right to stop; an ethics review before any
publication (OUT-Q2). Nothing here sends a message to a family or a teacher.
