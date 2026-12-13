"""Advisory orchestration with deterministic, non-authorizing summaries."""

from __future__ import annotations

from .contracts import (
    AdvisoryContext,
    AdvisorySummary,
    AdvisorRole,
    AgentOpinion,
    ContractValidationError,
)
from .providers import OpinionProvider, RuleBasedProvider


class AdvisoryOrchestrator:
    """Collect one validated opinion per role and summarize without taking action."""

    def __init__(self, provider: OpinionProvider | None = None) -> None:
        self._provider = provider if provider is not None else RuleBasedProvider()

    def summarize(self, context: AdvisoryContext) -> AdvisorySummary:
        if not isinstance(context, AdvisoryContext):
            raise ContractValidationError("context must be an AdvisoryContext")

        opinions: list[AgentOpinion] = []
        for role in AdvisorRole:
            opinion = self._provider.opinion_for(role, context)
            if not isinstance(opinion, AgentOpinion):
                raise ContractValidationError("provider returned a non-opinion result")
            if opinion.role is not role:
                raise ContractValidationError("provider returned an opinion for the wrong role")
            if not set(opinion.evidence_refs).issubset(context.evidence_ids):
                raise ContractValidationError("provider referenced evidence outside the supplied context")
            opinions.append(opinion)

        return AdvisorySummary(
            run_id=context.run_id,
            interval_start=context.interval_start,
            interval_end=context.interval_end,
            snapshot_ref=context.snapshot_ref,
            opinions=tuple(opinions),
        )
