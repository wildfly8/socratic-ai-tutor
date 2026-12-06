"""What the curriculum context offers other contexts: the only module they may import from it (constitution, Dependency Rules).

The published language (`types`: the inquiry language of contracts/curriculum-api.md), the ports (`ports`: `CurriculumPort`,
`Retrieval`, `AssessmentPort`, `ConceptLabels`) and, for the tests of the contexts that consume them, a synthetic published inquiry
and a minimal in-memory reader (`fakes`). `TermSpec` is the shared kernel's (`socratic_ai_tutor.shared.lexicon`), re-exported so that
a consumer imports its contract from one place; so are `states`, `covers` and `normalize`, the one term matcher.

The earlier word and lesson-plan language (`ItemRef`, `PlanRef`, `PublishedPlan`, `PublishedItem`, `PublishedStep`, `Asset`,
`AssessmentAssets`, `Pronunciation`, `L1Lines`, `PlanParams`, `NoPlan`, `UnknownItem`, `WordLabels`, `LeakSpec`, `leaks`) is gone
(2026-12-03 b): the names below replace it.
"""

from socratic_ai_tutor.shared.lexicon import covers, normalize, states

from .fakes import FakeCurriculum, fallback, synthetic_assessment_questions, synthetic_inquiry, synthetic_materials
from .ports import AssessmentPort, ConceptLabels, CurriculumPort, Retrieval
from .types import (
    AssessmentOption,
    AssessmentQuestion,
    ClaimRef,
    ConceptRef,
    Fallback,
    Fallbacks,
    InquiryRef,
    Ladder,
    Material,
    NoInquiry,
    Origin,
    Phase,
    ProgressView,
    PublishedClaim,
    PublishedConcept,
    PublishedInquiry,
    PublishedMisconception,
    PublishedQuestion,
    RubricElement,
    Source,
    TermSpec,
    UnknownInquiry,
)

__all__ = [
    "AssessmentOption", "AssessmentPort", "AssessmentQuestion", "ClaimRef", "ConceptLabels", "ConceptRef", "CurriculumPort",
    "FakeCurriculum", "Fallback", "Fallbacks", "InquiryRef", "Ladder", "Material", "NoInquiry", "Origin", "Phase", "ProgressView",
    "PublishedClaim", "PublishedConcept", "PublishedInquiry", "PublishedMisconception", "PublishedQuestion", "Retrieval",
    "RubricElement", "Source", "TermSpec", "UnknownInquiry", "covers", "fallback", "normalize", "states",
    "synthetic_assessment_questions", "synthetic_inquiry", "synthetic_materials",
]
