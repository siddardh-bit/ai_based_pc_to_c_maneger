"""Typed, validated contracts for advisory-only AI coordination."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
from enum import Enum
from typing import AbstractSet, ClassVar, Mapping, TypeVar


SCHEMA_VERSION = "1.0"
INTERVAL_LENGTH = timedelta(minutes=15)
_MAX_ID_LENGTH = 160
_MAX_SUMMARY_LENGTH = 1_000
_MAX_UNCERTAINTY_BASIS_LENGTH = 500
_MAX_CONCERNS = 8
_MAX_CONCERN_LENGTH = 250
_MAX_EVIDENCE_REFERENCES = 32
_EnumType = TypeVar("_EnumType", bound=Enum)


class ContractValidationError(ValueError):
    """Raised when an advisory contract is missing, malformed, or out of scope."""


class AdvisorRole(str, Enum):
    HOUSEHOLD_ADVOCATE = "household_advocate"
    FORECAST_ANALYST = "forecast_analyst"
    MARKET_ANALYST = "market_analyst"
    SAFETY_REVIEWER = "safety_reviewer"


class Recommendation(str, Enum):
    SUPPORT = "support"
    CONCERN = "concern"
    ABSTAIN = "abstain"


class UncertaintyLevel(str, Enum):
    UNKNOWN = "unknown"
    LOW = "low"
    MODERATE = "moderate"
    HIGH = "high"


class AdvisorySignal(str, Enum):
    ESSENTIAL_LOAD_AT_RISK = "essential_load_at_risk"
    FORECAST_UNCERTAIN = "forecast_uncertain"
    COST_OUTLIER = "cost_outlier"
    POLICY_CONFLICT = "policy_conflict"
    INPUT_STALE = "input_stale"


class DataScope(str, Enum):
    """Declares whether a context is safe for the optional model adapter."""

    SYNTHETIC_OR_PUBLIC = "synthetic_or_public"
    HOUSEHOLD_OR_USER = "household_or_user"


def _text(value: object, field: str, max_length: int) -> str:
    if not isinstance(value, str):
        raise ContractValidationError(f"{field} must be a string")
    normalized = value.strip()
    if not normalized:
        raise ContractValidationError(f"{field} must not be empty")
    if len(normalized) > max_length:
        raise ContractValidationError(f"{field} exceeds its maximum length")
    return normalized


def _parse_enum(enum_type: type[_EnumType], value: object, field: str) -> _EnumType:
    try:
        return enum_type(value)
    except (TypeError, ValueError):
        raise ContractValidationError(f"{field} has an unsupported value") from None


def _validate_interval(start: object, end: object) -> None:
    if not isinstance(start, datetime) or not isinstance(end, datetime):
        raise ContractValidationError("interval bounds must be datetime values")
    if start.utcoffset() != timedelta(0) or end.utcoffset() != timedelta(0):
        raise ContractValidationError("interval bounds must be timezone-aware UTC instants")
    if start.minute % 15 != 0 or start.second or start.microsecond:
        raise ContractValidationError("interval_start must align to a 15-minute boundary")
    if end - start != INTERVAL_LENGTH:
        raise ContractValidationError("advisory context must cover exactly one 15-minute interval")


@dataclass(frozen=True, slots=True)
class EvidenceReference:
    """Opaque reference to validated evidence; it carries no raw household text."""

    evidence_id: str
    signal: AdvisorySignal
    schema_version: str = SCHEMA_VERSION

    def __post_init__(self) -> None:
        object.__setattr__(self, "evidence_id", _text(self.evidence_id, "evidence_id", _MAX_ID_LENGTH))
        if not isinstance(self.signal, AdvisorySignal):
            raise ContractValidationError("signal must be an AdvisorySignal")
        if self.schema_version != SCHEMA_VERSION:
            raise ContractValidationError("unsupported evidence schema_version")


@dataclass(frozen=True, slots=True)
class UncertaintyAssessment:
    """Qualitative uncertainty; this is not a calibrated probability."""

    level: UncertaintyLevel
    basis: str
    schema_version: str = SCHEMA_VERSION

    def __post_init__(self) -> None:
        if not isinstance(self.level, UncertaintyLevel):
            raise ContractValidationError("level must be an UncertaintyLevel")
        if self.schema_version != SCHEMA_VERSION:
            raise ContractValidationError("unsupported uncertainty schema_version")
        object.__setattr__(
            self,
            "basis",
            _text(self.basis, "uncertainty.basis", _MAX_UNCERTAINTY_BASIS_LENGTH),
        )

    @classmethod
    def from_mapping(cls, value: object) -> UncertaintyAssessment:
        if not isinstance(value, Mapping) or set(value) != {"schema_version", "level", "basis"}:
            raise ContractValidationError("uncertainty must contain exactly schema_version, level, and basis")
        if value["schema_version"] != SCHEMA_VERSION:
            raise ContractValidationError("unsupported uncertainty schema_version")
        return cls(
            level=_parse_enum(UncertaintyLevel, value["level"], "uncertainty.level"),
            basis=_text(value["basis"], "uncertainty.basis", _MAX_UNCERTAINTY_BASIS_LENGTH),
        )

    def to_payload(self) -> dict[str, str]:
        return {"schema_version": self.schema_version, "level": self.level.value, "basis": self.basis}


@dataclass(frozen=True, slots=True)
class AdvisoryContext:
    """Minimal coordinator context; no participant profile or free-form user prompt."""

    run_id: str
    interval_start: datetime
    interval_end: datetime
    snapshot_ref: str
    evidence: tuple[EvidenceReference, ...] = ()
    data_scope: DataScope = DataScope.HOUSEHOLD_OR_USER
    schema_version: str = SCHEMA_VERSION

    def __post_init__(self) -> None:
        object.__setattr__(self, "run_id", _text(self.run_id, "run_id", _MAX_ID_LENGTH))
        object.__setattr__(self, "snapshot_ref", _text(self.snapshot_ref, "snapshot_ref", _MAX_ID_LENGTH))
        _validate_interval(self.interval_start, self.interval_end)
        if self.schema_version != SCHEMA_VERSION:
            raise ContractValidationError("unsupported context schema_version")
        if not isinstance(self.data_scope, DataScope):
            raise ContractValidationError("data_scope must be a DataScope")
        if not isinstance(self.evidence, (tuple, list)):
            raise ContractValidationError("evidence must be a sequence of EvidenceReference values")
        evidence = tuple(self.evidence)
        if len(evidence) > _MAX_EVIDENCE_REFERENCES:
            raise ContractValidationError("too many evidence references")
        if any(not isinstance(item, EvidenceReference) for item in evidence):
            raise ContractValidationError("evidence must contain EvidenceReference values")
        evidence_ids = [item.evidence_id for item in evidence]
        if len(evidence_ids) != len(set(evidence_ids)):
            raise ContractValidationError("evidence IDs must be unique")
        object.__setattr__(self, "evidence", evidence)

    @property
    def signals(self) -> frozenset[AdvisorySignal]:
        return frozenset(item.signal for item in self.evidence)

    @property
    def evidence_ids(self) -> frozenset[str]:
        return frozenset(item.evidence_id for item in self.evidence)


@dataclass(frozen=True, slots=True)
class AgentOpinion:
    """A validated advisory opinion; it cannot represent an approval or action."""

    role: AdvisorRole
    recommendation: Recommendation
    summary: str
    evidence_refs: tuple[str, ...]
    uncertainty: UncertaintyAssessment
    dissent: bool
    concerns: tuple[str, ...] = ()
    schema_version: str = SCHEMA_VERSION

    AUTHORITY: ClassVar[str] = "advisory_only"

    def __post_init__(self) -> None:
        if not isinstance(self.role, AdvisorRole):
            raise ContractValidationError("role must be an AdvisorRole")
        if not isinstance(self.recommendation, Recommendation):
            raise ContractValidationError("recommendation must be a Recommendation")
        object.__setattr__(self, "summary", _text(self.summary, "summary", _MAX_SUMMARY_LENGTH))
        if not isinstance(self.uncertainty, UncertaintyAssessment):
            raise ContractValidationError("uncertainty must be an UncertaintyAssessment")
        if type(self.dissent) is not bool:
            raise ContractValidationError("dissent must be a boolean")
        if self.schema_version != SCHEMA_VERSION:
            raise ContractValidationError("unsupported opinion schema_version")

        if not isinstance(self.evidence_refs, (tuple, list)):
            raise ContractValidationError("evidence_refs must be a sequence of strings")
        evidence_refs = tuple(_text(ref, "evidence_refs[]", _MAX_ID_LENGTH) for ref in self.evidence_refs)
        if len(evidence_refs) > _MAX_EVIDENCE_REFERENCES:
            raise ContractValidationError("too many evidence references")
        if len(evidence_refs) != len(set(evidence_refs)):
            raise ContractValidationError("evidence references must be unique")
        object.__setattr__(self, "evidence_refs", evidence_refs)

        if not isinstance(self.concerns, (tuple, list)):
            raise ContractValidationError("concerns must be a sequence of strings")
        concerns = tuple(_text(item, "concerns[]", _MAX_CONCERN_LENGTH) for item in self.concerns)
        if len(concerns) > _MAX_CONCERNS:
            raise ContractValidationError("too many concerns")
        object.__setattr__(self, "concerns", concerns)

    @classmethod
    def from_mapping(
        cls,
        value: object,
        *,
        expected_role: AdvisorRole | None = None,
        allowed_evidence_refs: AbstractSet[str] | None = None,
    ) -> AgentOpinion:
        required = {
            "schema_version",
            "role",
            "recommendation",
            "summary",
            "evidence_refs",
            "uncertainty",
            "dissent",
            "concerns",
        }
        if not isinstance(value, Mapping) or set(value) != required:
            raise ContractValidationError("opinion must contain exactly the supported fields")
        role = _parse_enum(AdvisorRole, value["role"], "role")
        if expected_role is not None and role is not expected_role:
            raise ContractValidationError("opinion role does not match the requested role")
        recommendation = _parse_enum(Recommendation, value["recommendation"], "recommendation")
        raw_refs = value["evidence_refs"]
        if not isinstance(raw_refs, (list, tuple)) or any(not isinstance(ref, str) for ref in raw_refs):
            raise ContractValidationError("evidence_refs must be a list of strings")
        raw_concerns = value["concerns"]
        if not isinstance(raw_concerns, (list, tuple)) or any(not isinstance(item, str) for item in raw_concerns):
            raise ContractValidationError("concerns must be a list of strings")
        if type(value["dissent"]) is not bool:
            raise ContractValidationError("dissent must be a boolean")
        if value["schema_version"] != SCHEMA_VERSION:
            raise ContractValidationError("unsupported opinion schema_version")

        opinion = cls(
            role=role,
            recommendation=recommendation,
            summary=_text(value["summary"], "summary", _MAX_SUMMARY_LENGTH),
            evidence_refs=tuple(raw_refs),
            uncertainty=UncertaintyAssessment.from_mapping(value["uncertainty"]),
            dissent=value["dissent"],
            concerns=tuple(raw_concerns),
            schema_version=SCHEMA_VERSION,
        )
        if allowed_evidence_refs is not None and not set(opinion.evidence_refs).issubset(allowed_evidence_refs):
            raise ContractValidationError("opinion references evidence outside the supplied context")
        return opinion

    def to_payload(self) -> dict[str, object]:
        return {
            "schema_version": self.schema_version,
            "role": self.role.value,
            "recommendation": self.recommendation.value,
            "summary": self.summary,
            "evidence_refs": list(self.evidence_refs),
            "uncertainty": self.uncertainty.to_payload(),
            "dissent": self.dissent,
            "concerns": list(self.concerns),
        }

    @property
    def authority(self) -> str:
        return self.AUTHORITY


@dataclass(frozen=True, slots=True)
class AdvisorySummary:
    """Deterministic summary of opinions; intentionally has no action fields."""

    run_id: str
    interval_start: datetime
    interval_end: datetime
    snapshot_ref: str
    opinions: tuple[AgentOpinion, ...]
    schema_version: str = SCHEMA_VERSION

    AUTHORITY: ClassVar[str] = "advisory_only"

    def __post_init__(self) -> None:
        object.__setattr__(self, "run_id", _text(self.run_id, "run_id", _MAX_ID_LENGTH))
        object.__setattr__(self, "snapshot_ref", _text(self.snapshot_ref, "snapshot_ref", _MAX_ID_LENGTH))
        _validate_interval(self.interval_start, self.interval_end)
        if self.schema_version != SCHEMA_VERSION:
            raise ContractValidationError("unsupported summary schema_version")
        if not isinstance(self.opinions, (tuple, list)):
            raise ContractValidationError("opinions must be a sequence of AgentOpinion values")
        opinions = tuple(self.opinions)
        if any(not isinstance(opinion, AgentOpinion) for opinion in opinions):
            raise ContractValidationError("opinions must contain AgentOpinion values")
        roles = [opinion.role for opinion in opinions]
        if len(roles) != len(set(roles)) or set(roles) != set(AdvisorRole):
            raise ContractValidationError("summary must contain exactly one opinion per advisor role")
        object.__setattr__(self, "opinions", tuple(sorted(opinions, key=lambda opinion: opinion.role.value)))

    @property
    def authority(self) -> str:
        return self.AUTHORITY

    @property
    def authorizes_trade(self) -> bool:
        return False

    @property
    def authorizes_grid_or_device_action(self) -> bool:
        return False

    @property
    def concern_roles(self) -> tuple[AdvisorRole, ...]:
        return tuple(
            opinion.role
            for opinion in self.opinions
            if opinion.recommendation is Recommendation.CONCERN or opinion.dissent
        )

    @property
    def dissenting_roles(self) -> tuple[AdvisorRole, ...]:
        return tuple(opinion.role for opinion in self.opinions if opinion.dissent)

    @property
    def summary_text(self) -> str:
        concerns = ", ".join(role.value for role in self.concern_roles) or "none flagged"
        dissent = ", ".join(role.value for role in self.dissenting_roles) or "none recorded"
        return (
            f"Advisory only: {len(self.opinions)} roles responded; "
            f"concerns: {concerns}; dissent: {dissent}. This is not an approval."
        )
