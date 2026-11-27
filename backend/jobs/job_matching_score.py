"""Score mandatory job requirements without calling a provider."""

from collections.abc import Iterable
from dataclasses import dataclass
from typing import Literal

RequirementPriority = Literal["mandatory", "preferred"]
EvidenceStatus = Literal["demonstrated", "partially_demonstrated", "not_evidenced"]
MatchCategory = Literal["strong_match", "medium_match", "weak_match", "insufficient_information"]


@dataclass(frozen=True)
class AssessedRequirement:
    text: str
    priority: RequirementPriority
    status: EvidenceStatus

    def __post_init__(self):
        if not isinstance(self.text, str) or not self.text.strip():
            raise ValueError("Requirement text must be nonblank.")
        if self.priority not in ("mandatory", "preferred"):
            raise ValueError("Invalid requirement priority.")
        if self.status not in ("demonstrated", "partially_demonstrated", "not_evidenced"):
            raise ValueError("Invalid evidence status.")


@dataclass(frozen=True)
class MatchScore:
    category: MatchCategory
    percentage: float | None
    fully_demonstrated: int
    total_mandatory: int


def score_mandatory_requirements(
    requirements: Iterable[AssessedRequirement], *, reliable: bool = True,
) -> MatchScore:
    """Score assessed requirements. Reliability is decided by the caller."""
    if type(reliable) is not bool:
        raise ValueError("Reliability must be a boolean.")

    mandatory = {}
    for item in requirements:
        if not isinstance(item, AssessedRequirement):
            raise TypeError("Expected an assessed requirement.")
        if item.priority == "mandatory":
            key = " ".join(item.text.casefold().split())
            if key in mandatory:
                raise ValueError("Duplicate mandatory requirement.")
            mandatory[key] = item.status

    total = len(mandatory)
    achieved = sum(status == "demonstrated" for status in mandatory.values())
    if not reliable or not total:
        return MatchScore("insufficient_information", None, achieved, total)

    if achieved == total:
        category = "strong_match"
    elif achieved * 5 >= total * 4:
        category = "medium_match"
    else:
        category = "weak_match"
    return MatchScore(category, achieved * 100 / total, achieved, total)
