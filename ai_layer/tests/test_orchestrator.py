from __future__ import annotations

import unittest
from datetime import datetime, timedelta, timezone

from ai_layer import (
    AdvisoryContext,
    AdvisoryOrchestrator,
    AdvisorySignal,
    AdvisorRole,
    AgentOpinion,
    ContractValidationError,
    EvidenceReference,
    Recommendation,
    RuleBasedProvider,
    StaticMockProvider,
    UncertaintyAssessment,
    UncertaintyLevel,
)


def fixture_context() -> AdvisoryContext:
    start = datetime(2026, 12, 10, 9, 0, tzinfo=timezone.utc)
    return AdvisoryContext(
        run_id="synthetic-run",
        interval_start=start,
        interval_end=start + timedelta(minutes=15),
        snapshot_ref="synthetic-snapshot",
        evidence=(
            EvidenceReference("e-essential", AdvisorySignal.ESSENTIAL_LOAD_AT_RISK),
            EvidenceReference("e-forecast", AdvisorySignal.FORECAST_UNCERTAIN),
            EvidenceReference("e-cost", AdvisorySignal.COST_OUTLIER),
            EvidenceReference("e-policy", AdvisorySignal.POLICY_CONFLICT),
        ),
    )


class WrongRoleProvider:
    def opinion_for(self, role: AdvisorRole, context: AdvisoryContext) -> AgentOpinion:
        return AgentOpinion(
            role=AdvisorRole.SAFETY_REVIEWER,
            recommendation=Recommendation.ABSTAIN,
            summary="Wrong role fixture.",
            evidence_refs=(),
            uncertainty=UncertaintyAssessment(UncertaintyLevel.UNKNOWN, "Synthetic test."),
            dissent=False,
        )


class OrchestratorTests(unittest.TestCase):
    def test_default_rule_provider_returns_all_roles_and_advisory_summary(self) -> None:
        orchestrator = AdvisoryOrchestrator()
        context = fixture_context()
        summary = orchestrator.summarize(context)

        self.assertIsInstance(orchestrator._provider, RuleBasedProvider)
        self.assertEqual({opinion.role for opinion in summary.opinions}, set(AdvisorRole))
        self.assertEqual(
            set(summary.concern_roles),
            {
                AdvisorRole.HOUSEHOLD_ADVOCATE,
                AdvisorRole.FORECAST_ANALYST,
                AdvisorRole.MARKET_ANALYST,
                AdvisorRole.SAFETY_REVIEWER,
            },
        )
        self.assertEqual(summary.authority, "advisory_only")
        self.assertFalse(summary.authorizes_trade)
        self.assertFalse(summary.authorizes_grid_or_device_action)
        self.assertIn("This is not an approval.", summary.summary_text)
        self.assertEqual(summary, orchestrator.summarize(context))

    def test_mock_provider_is_usable_offline(self) -> None:
        context = fixture_context()
        opinions = {
            role: AgentOpinion(
                role=role,
                recommendation=Recommendation.ABSTAIN,
                summary="Synthetic mock opinion.",
                evidence_refs=(),
                uncertainty=UncertaintyAssessment(UncertaintyLevel.UNKNOWN, "Mock fixture."),
                dissent=False,
            )
            for role in AdvisorRole
        }
        summary = AdvisoryOrchestrator(StaticMockProvider(opinions)).summarize(context)
        self.assertEqual(len(summary.opinions), len(AdvisorRole))
        self.assertEqual(summary.concern_roles, ())

    def test_invalid_provider_role_is_rejected_not_silently_replaced(self) -> None:
        with self.assertRaises(ContractValidationError):
            AdvisoryOrchestrator(WrongRoleProvider()).summarize(fixture_context())


if __name__ == "__main__":
    unittest.main()
