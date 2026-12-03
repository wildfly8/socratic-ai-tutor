"""What the curriculum context offers other contexts: the only module they may import from it (constitution, Dependency Rules).

The published language (`types`) and the ports (`ports`): `CurriculumPort`, `Retrieval`, `AssessmentPort`, `WordLabels`. `LeakSpec` and
`leaks` are the shared kernel's (`socratic_ai_tutor.shared.lexicon`), re-exported so that a consumer imports its contract from one place.
"""

from .ports import AssessmentPort, CurriculumPort, Retrieval, WordLabels
from .types import (
    AssessmentAssets,
    Asset,
    Fallback,
    ItemRef,
    L1Lines,
    LeakSpec,
    NoPlan,
    PlanParams,
    PlanRef,
    ProgressView,
    Pronunciation,
    PublishedItem,
    PublishedPlan,
    PublishedStep,
    Source,
    UnknownItem,
    leaks,
)

__all__ = [
    "Asset", "AssessmentAssets", "AssessmentPort", "CurriculumPort", "Fallback", "ItemRef", "L1Lines", "LeakSpec", "NoPlan",
    "PlanParams", "PlanRef", "ProgressView", "Pronunciation", "PublishedItem", "PublishedPlan", "PublishedStep", "Retrieval",
    "Source", "UnknownItem", "WordLabels", "leaks",
]
