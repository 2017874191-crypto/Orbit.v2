"""Host-owned artifact evidence. Never infer a verdict from model text."""

from dataclasses import dataclass, field
from typing import Literal


@dataclass(frozen=True)
class ArtifactCheck:
    verdict: Literal["unchecked", "passed", "failed", "error"] = "unchecked"
    reason: str = "no_contract"
    sha256: str | None = None


@dataclass(frozen=True)
class DeliveryReport:
    execution: str = "completed"
    artifact: ArtifactCheck = ArtifactCheck()
    decision: str = field(init=False)

    def __post_init__(self) -> None:
        match self.artifact.verdict:
            case "passed":
                decision = "accepted" if self.execution == "completed" else "review_execution"
            case "failed":
                decision = "review_artifact"
            case "unchecked":
                decision = "unchecked" if self.execution == "completed" else "review_execution"
            case _:
                decision = "review_verifier"
        object.__setattr__(self, "decision", decision)
