"""Builders of inquiry content for the curriculum tests (specs/003-curriculum T102): invented inquiries over four invented topics.

`build_content` makes an inquiry of one to four claims that satisfies every check of publication (complete, leak-free, readable, licensed);
`full_evidence` makes the approvals and pre-approvals that go with it. `catalogue` lists the **defects** of a content, each of which breaks
exactly one thing, so a test (and the property generators) know by construction which predicate of publication refuses the content first, and
with which problem; `ALLOWED_SAYINGS` lists the places where a text may say a concealed term without a leak. Nothing here is a real essay or
a real learner: the four topics (evidence, sampling, correlation, definitions) are invented, and their vocabularies do not overlap, so that the
texts of one claim never state a term of another, in whatever order the claims are taught.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass, replace
from datetime import UTC, datetime

from socratic_ai_tutor.curriculum.domain.canonical import sha256_hex
from socratic_ai_tutor.curriculum.domain.content import Format, MaterialKind, Provenance, Source, Usage
from socratic_ai_tutor.curriculum.domain.inquiry import (
    Approval,
    AssessmentQuestion,
    Claim,
    Concept,
    Fallbacks,
    InquiryContent,
    Material,
    Misconception,
    Option,
    Preapproval,
    RubricElement,
    TeachingQuestion,
)
from socratic_ai_tutor.shared.lexicon import TermSpec

NOW = datetime(2027, 1, 18, 9, 0, tzinfo=UTC)
INQUIRY_ID = "inquiry-1"  # the id of every synthetic inquiry (the defect `prerequisite.itself` names it)
REVIEWER, SECOND_REVIEWER, DRAFTER = "reviewer-1", "reviewer-2", "drafter-model"  # the drafting step's own id is never in the directory
ORIGIN = Provenance("onto-kb", "doc-synthetic-1", "synthetic-essay.md", datetime(2026, 11, 2, 18, 4, tzinfo=UTC),
                    "sha256:" + sha256_hex("a synthetic essay body"))
OWN = Source("in-house", "in-house", ORIGIN)
UNLICENSED = Source("in-house", "synthetic-unlicensed", ORIGIN)  # a licence that is not in the table admits nothing (S4)
FALLBACKS = Fallbacks(
    frame="Today we will think together about how we come to trust what we are told.",
    probe="Can you say a little more about why you think so?",
    summarise="We looked at a few ideas and tried them out on everyday cases.",
    wrap_up="Thank you for thinking this through with me. We can stop here whenever you like.",
    re_engage="Take your time. Shall we pick up where we were?",
)
TITLE = "How do we come to trust a claim?"


@dataclass(frozen=True)
class Topic:
    """One invented claim with everything an inquiry says about it. `terms` are the forms of its two concealed terms."""

    concept: tuple[str, str]
    claim: str
    element: str
    accepts: tuple[str, ...]
    terms: tuple[tuple[str, ...], tuple[str, ...]]
    allow: tuple[str, ...]  # allow-patterns of the first term
    trigger: tuple[str, ...]
    misconception: tuple[str, str, str]  # description, probe, challenge
    question: str
    ladder: tuple[str, str, str, str]
    explanation: str
    acknowledge: str
    redirect: str
    scaffold: str
    excerpt: str
    explain_question: str
    choice: tuple[str, tuple[str, str, str]]  # the stem and three options of which the first is correct


TOPICS: tuple[Topic, ...] = (
    Topic(
        ("evidence", "support from a result"),
        "A result supports a claim only when it could have turned out otherwise, so a claim that fits every result has earned no support.",
        "a result counts in favour of a claim only if it could have gone against it",
        ("turned out otherwise", "turn out otherwise"),
        (("evidence", "evidential", "evidentially"), ("turned out otherwise", "turn out otherwise", "could have been different")),
        ("evidence of absence",),
        ("any result fits", "every result fits", "nothing could count against it"),
        ("Taking a claim that fits every result to be well supported.",
         "If a claim would have been called a success whatever happened, what has it really shown?",
         "A forecaster says tomorrow will be wet or dry. Which weather would prove the forecaster wrong?"),
        "Suppose a forecaster says tomorrow will be wet or dry, and then it is one of the two. Has the forecaster shown any skill?",
        ("Put another way: what would the forecaster have said if the weather had gone the other way?",
         "Think about a prediction that no weather could ever contradict. What does it tell us?",
         "Compare two forecasters: one says it will rain at noon, the other says it will be wet or dry. Which one took a risk?",
         "Part of the idea is that a statement which fits every outcome tells us nothing about which outcome to expect."),
        "A claim earns support from a result only when that result could have turned out otherwise. The wet-or-dry prediction fits every "
        "outcome, so no outcome could count against it, and the support it seems to earn is empty. Evidence matters when it puts the claim at risk.",
        "Yes, a prediction that no outcome could contradict gives us nothing to rely on.",
        "Let us come back to the forecaster: what would count as a failure of the prediction?",
        "A coin is tossed, and a friend says it will land heads or tails.",
        "A test of a medicine is informative when a failure was possible: the patients could have got worse.",
        "In your own words: when does a result count in favour of a claim, and when does it not?",
        ("Which situation gives the strongest support for the claim that a tonic cures colds?",
         ("A trial in which people who took the tonic could still have caught colds, and few did.",
          "A trial in which every outcome would have been described as a success.",
          "A story from one friend who felt better.")),
    ),
    Topic(
        ("sampling", "sampling a group"),
        "A sample tells us about a whole group only when every member of the group had the same chance of being picked.",
        "the way the people were picked matters more than how many were picked",
        ("same chance", "equal chance"),
        (("sample", "samples", "sampled", "sampling"), ("same chance", "equal chance", "equally likely")),
        ("sample of one",),
        ("bigger is always better", "a big group is enough", "just ask more people"),
        ("Believing that asking more people always repairs a badly chosen group.",
         "If a radio station only hears from people who phone in, does asking a thousand of them help?",
         "Imagine a poll about school food taken only among the students who eat in the canteen. What would it miss?"),
        "A website asks its visitors if they like it, and nearly everyone says yes. Does that tell us what the whole town thinks?",
        ("Let me ask it differently: who is missing from the people who answered?",
         "Think about someone in town who never visits the website. Could that person have been asked?",
         "Compare asking every tenth person on the street with asking whoever walks past the shop. Which gives a fairer picture?",
         "Part of the idea is that the way people are picked decides what their answers can tell us about everyone."),
        "A sample can stand for the whole group only when every member had the same chance of being picked. The website's visitors picked "
        "themselves, so people who never visit had no chance at all. Their answers describe the visitors and nobody else.",
        "Yes, the answers only describe the people who had a chance to give them.",
        "Let us return to the website: who never had a chance to answer?",
        "A school newspaper polls only the students who wait outside the principal's office.",
        "A pollster who rings landline numbers at noon reaches mostly retired people: the method decides who is heard.",
        "In your own words: what must be true of the way people are picked before their answers can describe a whole group?",
        ("A club wants to know what all its members think. Which way of choosing people to ask is best?",
         ("Draw names from the full member list by lot.", "Ask whoever comes to the Saturday meeting.", "Ask the members who joined first.")),
    ),
    Topic(
        ("correlation", "things that vary together"),
        "Two things that rise and fall together need not be linked by cause and effect: a third factor, or chance, can produce the pattern.",
        "a pattern of two things varying together does not by itself show that one brings about the other",
        ("cause and effect", "causation"),
        (("correlation", "correlations", "correlated", "correlate"), ("cause and effect", "causation", "causal")),
        (),
        ("must be the cause", "one causes the other", "so it caused"),
        ("Concluding that one of two things that vary together must be the reason for the other.",
         "Ice cream sales and sunburns both rise in July. Does one bring about the other?",
         "Towns with more fire engines have more fire damage. Should a town send its fire engines away?"),
        "Every summer, ice cream sales and sunburns rise at the same time. Should we ban ice cream to prevent sunburn?",
        ("Let me put it another way: is there anything else that is different in summer?",
         "Think about a hot day on the beach. What do people buy, and what happens to their skin?",
         "Compare two ideas: ice cream burns skin, or sunshine leads to both. Which one explains more?",
         "Part of the idea is that two things can move together because something else moves them both."),
        "Two things that rise together are correlated, but that pattern alone does not show cause and effect. Summer sun leads people to buy "
        "ice cream and to get burnt, so a third factor explains both. Banning ice cream would change nothing.",
        "Yes, the sunshine explains both, and the ice cream explains neither.",
        "Let us go back to the summer: what else changes when it is hot?",
        "Tall learners also tend to have larger shoes, yet nobody blames the shoes.",
        "In one city, the number of storks nesting and the number of babies born both went up for years: the pattern was real, the link was not.",
        "In your own words: why might two things rise together without one bringing about the other?",
        ("A study finds that students who sleep more get better marks. What can we safely say?",
         ("The two go together, but this alone does not show that sleep raises marks.", "Sleep must be the reason for the better marks.",
          "Marks must be the reason for more sleep.")),
    ),
    Topic(
        ("definition", "what makes a definition good"),
        "A definition is good only when its conditions are both necessary and sufficient: everything that fits it counts, and nothing that counts is left out.",
        "a good account of a word covers every case and excludes every non-case",
        ("necessary and sufficient",),
        (("definition", "definitions", "define", "defined"), ("necessary and sufficient", "both necessary and sufficient")),
        (),
        ("look it up", "dictionary", "everyone knows what it means"),
        ("Taking a word to be clear because everyone seems to use it.",
         "If you had to explain a game to someone who has never seen one, what would you say?",
         "Is a tomato a fruit or a vegetable? What do you need to settle it?"),
        "Someone says a chair is anything you can sit on. Is a rock by the lake a chair, then?",
        ("Let me ask it another way: does the rule give the answer you expected?",
         "Think about a table, a step and a hill. Which of them would the rule call a chair?",
         "Compare the rule with your own sense of a chair. Where do the two come apart?",
         "Part of the idea is that a rule can let in too much or shut out too much."),
        "A good account of a word must be both necessary and sufficient. Anything that is a chair must meet the rule, and anything that meets "
        "the rule must be a chair. The rule about sitting fails the second test, since rocks and steps pass it.",
        "Yes, the rule lets in things that are not chairs.",
        "Let us return to the rock: does the rule really make it a chair?",
        "A museum guide says a bird is any animal that flies, and a visitor points at a bat.",
        "Philosophers have often tried to say what knowledge is, and each proposed rule met a case that broke it.",
        "In your own words: what makes an account of a word good or bad?",
        ("Which rule for the word square is best?",
         ("A shape with four straight sides of equal length and four right angles.", "A shape with four sides.", "Any shape that looks boxy.")),
    ),
)


def spec(forms: Sequence[str], allow: Sequence[str] = ()) -> TermSpec:
    return TermSpec(tuple(forms), tuple(allow))


def claim_id(topic: int) -> str:
    return f"c{topic + 1}"


def build_content(
    claims: int = 2, *, order: Sequence[int] | None = None, minors: bool = False, source: Source = OWN, extras: bool = True,
    prerequisites: Sequence[str] = (),
) -> InquiryContent:
    """An inquiry of `claims` (1 to 4) claims, taught in `order` (a permutation of `range(claims)`; position `p` is the question `q<p>`),
    that satisfies every check of publication. With `extras` each claim also has an assessment question of each format and the two
    materials of its teaching question."""
    if not 1 <= claims <= len(TOPICS):
        raise ValueError(f"an invented inquiry has 1 to {len(TOPICS)} claims")
    taught = list(range(claims)) if order is None else list(order)
    if sorted(taught) != list(range(claims)):
        raise ValueError("the order is a permutation of the claims")
    concepts, made_claims, questions, materials = [], [], [], []
    for index in range(claims):
        topic = TOPICS[index]
        concepts.append(Concept(*topic.concept))
        description, probe, challenge = topic.misconception
        made_claims.append(Claim(
            claim_id(index), (topic.concept[0],), topic.claim,
            (RubricElement("e1", topic.element, (spec(topic.accepts),)),),
            (spec(topic.terms[0], topic.allow), spec(topic.terms[1])),
            (Misconception("m1", description, spec(topic.trigger), probe, challenge),),
        ))
    for position, index in enumerate(taught, start=1):
        topic = TOPICS[index]
        questions.append(TeachingQuestion(f"q{position}", claim_id(index), topic.question, *topic.ladder, topic.explanation, topic.acknowledge,
                                          topic.redirect))
        if extras:
            materials.append(Material(f"m{position}a", f"q{position}", Usage.SCAFFOLD, MaterialKind.EXAMPLE, topic.scaffold))
            materials.append(Material(f"m{position}b", f"q{position}", Usage.EXPLANATION, MaterialKind.EXCERPT, topic.excerpt, "Section 2"))
    if extras:
        for index in range(claims):
            topic = TOPICS[index]
            stem, options = topic.choice
            questions.append(AssessmentQuestion(f"x{index + 1}", claim_id(index), Format.EXPLAIN, topic.explain_question))
            questions.append(AssessmentQuestion(
                f"y{index + 1}", claim_id(index), Format.CHOICE, stem,
                tuple(Option(f"o{number}", text, number == 1) for number, text in enumerate(options, start=1)),
            ))
    return InquiryContent(TITLE, minors, source, tuple(concepts), tuple(made_claims), tuple(questions), tuple(materials), tuple(prerequisites),
                          FALLBACKS)


def full_evidence(content: InquiryContent, reviewer: str = REVIEWER) -> tuple[frozenset[Approval], frozenset[Preapproval]]:
    """Every approval and pre-approval that `content` needs: one approval per unit at its current hash, one verdict per spoken text."""
    approvals = frozenset(Approval(unit.unit_id, unit.hash, reviewer, NOW) for unit in content.units)
    verdicts = frozenset(
        Preapproval(sha256_hex(item.text), f"verdict-{sha256_hex(item.text)[:16]}") for item in content.text_items if item.preapproved
    )
    return approvals, verdicts


# --- editing a content -----------------------------------------------------------------------------------------------------------


def with_question(content: InquiryContent, question_id: str, **fields: object) -> InquiryContent:
    return replace(content, questions=tuple(replace(q, **fields) if q.question_id == question_id else q for q in content.questions))


def with_claim(content: InquiryContent, claim: str, **fields: object) -> InquiryContent:
    return replace(content, claims=tuple(replace(c, **fields) if c.claim_id == claim else c for c in content.claims))


def with_material(content: InquiryContent, material_id: str, **fields: object) -> InquiryContent:
    return replace(content, materials=tuple(replace(m, **fields) if m.material_id == material_id else m for m in content.materials))


def say(text: str, form: str) -> str:
    """`text` with one more sentence that states `form`: a base text has at most two sentences, so the result is still readable."""
    return f"{text} Consider {form}."


def principal(content: InquiryContent, claim: str, number: int = 0) -> str:
    """The principal form of the `number`th concealed term of `claim`."""
    return next(c for c in content.claims if c.claim_id == claim).concealed[number].forms[0]


def variant(content: InquiryContent, claim: str, kind: str) -> str:
    """A form of one of the claim's concealed terms: the `principal` form of the first term, its last form (an `inflection`) or the last form of
    the second term (an `alias`, a different phrase for the idea). The leak check must catch all three, not only the principal form."""
    concealed = next(c for c in content.claims if c.claim_id == claim).concealed
    return {"principal": concealed[0].forms[0], "inflection": concealed[0].forms[-1], "alias": concealed[1].forms[-1]}[kind]


VARIANTS = ("principal", "inflection", "alias")


def position_claim(content: InquiryContent, position: int) -> str:
    """The claim of the teaching question at `position` (1-based)."""
    return content.teaching[position - 1].claim_id


# --- the catalogue of defects (T102) -------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Defect:
    """One thing broken: the predicate of `Publish` that refuses it first, the problem it finds and where, and how to break a content."""

    name: str
    predicate: str  # incomplete, leak, unreadable or unlicensed (an evidence defect is `unapproved`, made by `evidence_defects`)
    code: str
    where: str
    apply: Callable[[InquiryContent], InquiryContent]


TEACHING_PRE_ROLES = ("text", "l1", "l2", "l3", "l4", "redirect")  # the fields of a teaching question that say what precedes the explanation
TEXT_FIELDS = ("text", "l1", "l2", "l3", "l4", "explanation", "acknowledge", "redirect")


def _unit(question_id: str, field: str) -> str:
    return f"{question_id}.{field}"


def catalogue(content: InquiryContent) -> list[Defect]:
    """Every defect that can be made on `content` (a content from `build_content`): each breaks one thing, so the predicate that refuses the
    content first is known by construction. Which defects exist depends on the number of claims and on the order they are taught."""
    found: list[Defect] = []
    teaching = content.teaching
    last = len(teaching)

    # leaks: a concealed term said where it is still concealed (CUR-D28), in every role and at every position it is forbidden
    for position, question in enumerate(teaching, start=1):
        for kind in VARIANTS:
            own = variant(content, question.claim_id, kind)
            suffix = "" if kind == "principal" else f".{kind}"
            for field in TEACHING_PRE_ROLES:
                found.append(Defect(
                    f"leak.{question.question_id}.{field}{suffix}", "leak", "leak", _unit(question.question_id, field),
                    lambda c, q=question.question_id, f=field, form=own: with_question(
                        c, q, **{f: say(getattr(c.teaching[int(q[1:]) - 1], f), form)}),
                ))
            if position < last:  # the explanation and the acknowledgement may not state the term of a claim taught later
                later = variant(content, teaching[position].claim_id, kind)
                for field in ("explanation", "acknowledge"):
                    found.append(Defect(
                        f"leak.{question.question_id}.{field}{suffix}", "leak", "leak", _unit(question.question_id, field),
                        lambda c, q=question.question_id, f=field, form=later: with_question(
                            c, q, **{f: say(getattr(c.teaching[int(q[1:]) - 1], f), form)}),
                    ))
    for question in content.questions:
        if isinstance(question, AssessmentQuestion):  # an assessment question may not state its own claim's terms
            own_form = principal(content, question.claim_id)
            found.append(Defect(
                f"leak.{question.question_id}", "leak", "leak", f"{question.question_id}.text",
                lambda c, q=question.question_id, form=own_form: with_question(
                    c, q, text=say(next(x for x in c.questions if x.question_id == q).text, form)),
            ))
    first_claim = content.claims[0].claim_id
    for kind in VARIANTS:
        some = variant(content, first_claim, kind)
        suffix = "" if kind == "principal" else f".{kind}"
        found.append(Defect(f"leak.title{suffix}", "leak", "leak", "title", lambda c, form=some: replace(c, title=say(c.title, form))))
        for name in ("frame", "probe", "wrap_up", "re_engage"):  # a generic text may state no term of any claim
            found.append(Defect(
                f"leak.fallback.{name}{suffix}", "leak", "leak", f"fallback.{name}",
                lambda c, n=name, form=some: replace(c, fallbacks=replace(c.fallbacks, **{n: say(getattr(c.fallbacks, n), form)})),
            ))
    for claim in content.claims:  # a misconception's probe may not state a term that is still concealed at the claim's first question
        claim_form = principal(content, claim.claim_id)
        found.append(Defect(
            f"leak.probe.{claim.claim_id}", "leak", "leak", f"misconception.{claim.claim_id}.m1.probe",
            lambda c, cid=claim.claim_id, form=claim_form: with_claim(c, cid, misconceptions=tuple(
                replace(m, probe=say(m.probe, form)) for m in next(x for x in c.claims if x.claim_id == cid).misconceptions)),
        ))
    for material in content.materials:
        at = content.position_of(material.question_id)
        if at is None:
            continue
        if material.usage is Usage.SCAFFOLD:  # a scaffold material may not state a term that is still concealed at its question
            form = principal(content, position_claim(content, at))
            found.append(Defect(
                f"leak.material.{material.material_id}", "leak", "leak", f"material.{material.material_id}",
                lambda c, m=material.material_id, f=form: with_material(c, m, text=say(next(x for x in c.materials if x.material_id == m).text, f)),
            ))
        elif at < last:  # an explanation material may not state the term of a claim taught later
            form = principal(content, position_claim(content, at + 1))
            found.append(Defect(
                f"leak.material.{material.material_id}", "leak", "leak", f"material.{material.material_id}",
                lambda c, m=material.material_id, f=form: with_material(c, m, text=say(next(x for x in c.materials if x.material_id == m).text, f)),
            ))

    # incompleteness: a missing text of every role, a rubric form that no concealed term covers, shared forms, bad options, bad references
    for question in teaching:
        for field in TEXT_FIELDS:
            found.append(Defect(
                f"missing.{question.question_id}.{field}", "incomplete", "missing_text", _unit(question.question_id, field),
                lambda c, q=question.question_id, f=field: with_question(c, q, **{f: ""}),
            ))
    for name in ("frame", "probe", "summarise", "wrap_up", "re_engage"):
        found.append(Defect(
            f"missing.fallback.{name}", "incomplete", "missing_fallback", f"fallback.{name}",
            lambda c, n=name: replace(c, fallbacks=replace(c.fallbacks, **{n: ""})),
        ))
    found.append(Defect("missing.title", "incomplete", "missing_text", "title", lambda c: replace(c, title="")))
    found.append(Defect("missing.for_minors", "incomplete", "missing_field", "for_minors", lambda c: replace(c, for_minors=None)))
    found.append(Defect(
        "provenance.malformed", "incomplete", "bad_provenance", "source.origin",
        lambda c: replace(c, source=replace(c.source, origin=replace(c.source.origin, content_hash="sha256:not-a-hash"))),
    ))
    found.append(Defect(
        "provenance.missing", "incomplete", "bad_provenance", "source.origin", lambda c: replace(c, source=replace(c.source, origin=None)),
    ))
    for claim in content.claims:
        where = f"claim.{claim.claim_id}"
        found.append(Defect(
            f"rubric.not_concealed.{claim.claim_id}", "incomplete", "rubric_term_not_concealed", f"{where}.e1",
            lambda c, cid=claim.claim_id: with_claim(c, cid, rubric=tuple(
                replace(e, accepts=(*e.accepts, spec(("an unrelated phrase",)))) for e in next(x for x in c.claims if x.claim_id == cid).rubric)),
        ))
        found.append(Defect(f"rubric.none.{claim.claim_id}", "incomplete", "no_rubric", where, lambda c, cid=claim.claim_id: with_claim(c, cid, rubric=())))
        found.append(Defect(f"concealed.none.{claim.claim_id}", "incomplete", "no_concealed_term", where,
                            lambda c, cid=claim.claim_id: with_claim(c, cid, concealed=())))
        found.append(Defect(
            f"concept.unknown.{claim.claim_id}", "incomplete", "unknown_reference", where,
            lambda c, cid=claim.claim_id: with_claim(c, cid, concepts=("no-such-concept",)),
        ))
        found.append(Defect(
            f"taught.none.{claim.claim_id}", "incomplete", "no_teaching_question", where,
            lambda c, cid=claim.claim_id: replace(c, questions=tuple(q for q in c.questions if not (isinstance(q, TeachingQuestion) and q.claim_id == cid)),
                                                   materials=tuple(m for m in c.materials if m.question_id not in {
                                                       q.question_id for q in c.questions if isinstance(q, TeachingQuestion) and q.claim_id == cid})),
        ))
    if len(content.claims) >= 2:
        first, second = content.claims[0], content.claims[1]
        found.append(Defect(  # a form of the first claim's concealed term is also concealed by the second claim: WF4
            "shared.term", "incomplete", "shared_term", f"claim.{second.claim_id} claim.{first.claim_id}",
            lambda c, a=first.claim_id, b=second.claim_id: with_claim(c, b, concealed=(
                *next(x for x in c.claims if x.claim_id == b).concealed, spec((principal(c, a),)))),
        ))
    for question in content.questions:
        if isinstance(question, AssessmentQuestion) and question.format is Format.CHOICE:
            found.append(Defect(
                f"options.none_correct.{question.question_id}", "incomplete", "bad_options", question.question_id,
                lambda c, q=question.question_id: replace(c, questions=tuple(
                    replace(x, options=tuple(replace(o, correct=False) for o in x.options)) if x.question_id == q else x for x in c.questions)),
            ))
            found.append(Defect(
                f"options.two_correct.{question.question_id}", "incomplete", "bad_options", question.question_id,
                lambda c, q=question.question_id: replace(c, questions=tuple(
                    replace(x, options=tuple(replace(o, correct=True) for o in x.options)) if x.question_id == q else x for x in c.questions)),
            ))
    found.append(Defect(
        "prerequisite.itself", "incomplete", "bad_prerequisite", "prerequisite.inquiry-1", lambda c: replace(c, prerequisites=("inquiry-1",)),
    ))

    # readability (CUR-D33): a spoken text of four sentences, a sentence of 26 words, an explanation of seven sentences
    long_sentence = " ".join(["word"] * 26) + "."
    four = "One. Two. Three. Four."
    found.append(Defect("long.spoken_sentences", "unreadable", "unreadable", "q1.text", lambda c: with_question(c, "q1", text=four)))
    found.append(Defect("long.spoken_words", "unreadable", "unreadable", "q1.l2", lambda c: with_question(c, "q1", l2=long_sentence)))
    found.append(Defect("long.explanation", "unreadable", "unreadable", "q1.explanation",
                        lambda c: with_question(c, "q1", explanation=" ".join(["One more sentence here."] * 7))))
    found.append(Defect("long.fallback", "unreadable", "unreadable", "fallback.frame", lambda c: replace(c, fallbacks=replace(c.fallbacks, frame=four))))

    # licence (S4)
    found.append(Defect("licence.unknown", "unlicensed", "unlicensed", "title", lambda c: replace(c, source=UNLICENSED)))
    return found


# a text that may say a concealed term where the rules allow it: the content stays leak-free (CUR-D28)
def allowed_sayings(content: InquiryContent) -> list[tuple[str, Callable[[InquiryContent], InquiryContent]]]:
    """Places where saying a concealed term is not a leak: an explanation or an acknowledgement saying its own claim's term, the summary
    fallback saying any term, an option saying its claim's term, an explanation material saying its own question's claim's term."""
    found: list[tuple[str, Callable[[InquiryContent], InquiryContent]]] = []
    for position, question in enumerate(content.teaching, start=1):
        own = principal(content, question.claim_id)
        for field in ("explanation", "acknowledge"):
            found.append((f"{question.question_id}.{field}", lambda c, q=question.question_id, f=field, form=own: with_question(
                c, q, **{f: say(getattr(c.teaching[int(q[1:]) - 1], f), form)})))
        for earlier in range(position - 1):  # the explanation of a later question may state the terms of claims taught before
            before = principal(content, position_claim(content, earlier + 1))
            found.append((f"{question.question_id}.explanation.earlier", lambda c, q=question.question_id, form=before: with_question(
                c, q, explanation=say(c.teaching[int(q[1:]) - 1].explanation, form))))
    some = principal(content, content.claims[0].claim_id)
    found.append(("fallback.summarise", lambda c, form=some: replace(c, fallbacks=replace(c.fallbacks, summarise=say(c.fallbacks.summarise, form)))))
    for question in content.questions:
        if isinstance(question, AssessmentQuestion) and question.options:
            option_form = principal(content, question.claim_id)
            found.append((f"{question.question_id}.option", lambda c, q=question.question_id, form=option_form: replace(
                c, questions=tuple(replace(x, options=(replace(x.options[0], text=say(x.options[0].text, form)), *x.options[1:]))
                                   if x.question_id == q else x for x in c.questions))))
    return found


def evidence_defects(content: InquiryContent) -> dict[str, tuple[frozenset[Approval], frozenset[Preapproval]]]:
    """Evidence that is short by exactly one thing, for the predicate `unapproved`: a unit with no approval, a unit approved at a stale
    hash (the approval of an earlier version of its text), a unit approved by nobody but the drafting step is not a defect here (the
    workflow refuses that id before it is recorded), and a spoken text with no verdict."""
    approvals, verdicts = full_evidence(content)
    found: dict[str, tuple[frozenset[Approval], frozenset[Preapproval]]] = {"approval.all_missing": (frozenset(), verdicts),
                                                                           "verdict.all_missing": (approvals, frozenset())}
    # A content that a trace has edited down may have no second-level unit or no spoken text: the defects that need one are then not made
    # (the two that need nothing are), never a `StopIteration` out of the generator.
    some_unit = next((unit for unit in content.units if unit.unit_id.endswith(".l2")), None)
    if some_unit is not None:
        stale = Approval(some_unit.unit_id, "sha256:" + sha256_hex("an earlier text of this unit"), REVIEWER, NOW)
        kept = frozenset(a for a in approvals if a.unit_id != some_unit.unit_id)
        found["approval.none"] = (kept, verdicts)
        found["approval.stale"] = (kept | {stale}, verdicts)
    spoken = next((item for item in content.text_items if item.preapproved), None)
    if spoken is not None:
        found["verdict.none"] = (approvals, frozenset(v for v in verdicts if v.text_hash != sha256_hex(spoken.text)))
    return found
