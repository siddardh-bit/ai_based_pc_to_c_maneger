from __future__ import annotations

import unittest
from datetime import datetime, timedelta, timezone

from ai_layer import (
    SCHEMA_VERSION,
    AdvisoryContext,
    AdvisorySignal,
    AdvisorRole,
    AgentOpinion,
    ContractValidationError,
    DataScope,
    EvidenceReference,
    Recommendation,
    UncertaintyAssessment,
    UncertaintyLevel,
)


def make_context(
    *,
    evidence: tuple[EvidenceReference, ...] = (),
    data_scope: DataScope = DataScope.HOUSEHOLD_OR_USER,
) -> AdvisoryContext:
    start = datetime(2026, 12, 10, 9, 0, tzinfo=timezone.utc)
    return AdvisoryContext(
        run_id="run-synthetic",
        interval_start=start,
        interval_end=start + timedelta(minutes=15),
        snapshot_ref="snapshot-synthetic",
        evidence=evidence,
        data_scope=data_scope,
    )


def valid_opinion_payload() -> dict[str, object]:
    return {
        "schema_version": SCHEMA_VERSION,
        "role": AdvisorRole.MARKET_ANALYST.value,
        "recommendation": Recommendation.CONCERN.value,
        "summary": "A configured cost signal needs review.",
        "evidence_refs": ["evidence-cost"],
        "uncertainty": {
            "schema_version": SCHEMA_VERSION,
            "level": UncertaintyLevel.MODERATE.value,
            "basis": "Synthetic fixture only; not a calibrated probability.",
        },
        "dissent": False,
        "concerns": ["cost_outlier"],
    }


class ContractTests(unittest.TestCase):
    def test_context_requires_one_aligned_utc_interval(self) -> None:
        start = datetime(2026, 12, 10, 9, 0, tzinfo=timezone.utc)
        with self.assertRaises(ContractValidationError):
            AdvisoryContext("run", start.replace(tzinfo=None), start + timedelta(minutes=15), "snapshot")
        with self.assertRaises(ContractValidationError):
            AdvisoryContext("run", start + timedelta(minutes=1), start + timedelta(minutes=16), "snapshot")
        with self.assertRaises(ContractValidationError):
            AdvisoryContext("run", start, start + timedelta(minutes=10), "snapshot")

    def test_opinion_parser_accepts_only_known_schema_and_evidence(self) -> None:
        opinion = AgentOpinion.from_mapping(
            valid_opinion_payload(),
            expected_role=AdvisorRole.MARKET_ANALYST,
            allowed_evidence_refs={"evidence-cost"},
        )
        self.assertEqual(opinion.recommendation, Recommendation.CONCERN)
        self.assertEqual(opinion.authority, "advisory_only")

        extra_field = valid_opinion_payload()
        extra_field["action"] = "execute_trade"
        with self.assertRaises(ContractValidationError):
            AgentOpinion.from_mapping(extra_field)

        with self.assertRaises(ContractValidationError):
            AgentOpinion.from_mapping(
                valid_opinion_payload(),
                expected_role=AdvisorRole.SAFETY_REVIEWER,
            )
        with self.assertRaises(ContractValidationError):
            AgentOpinion.from_mapping(
                valid_opinion_payload(),
                allowed_evidence_refs={"different-evidence"},
            )

        invalid_version = valid_opinion_payload()
        invalid_version["schema_version"] = "2.0"
        with self.assertRaises(ContractValidationError):
            AgentOpinion.from_mapping(invalid_version)

    def test_invalid_boolean_and_uncertainty_are_rejected(self) -> None:
        payload = valid_opinion_payload()
        payload["dissent"] = "false"
        with self.assertRaises(ContractValidationError):
            AgentOpinion.from_mapping(payload)

        payload = valid_opinion_payload()
        payload["uncertainty"] = {
            "schema_version": SCHEMA_VERSION,
            "level": "certain",
            "basis": "test",
        }
        with self.assertRaises(ContractValidationError):
            AgentOpinion.from_mapping(payload)


if __name__ == "__main__":
    unittest.main()
