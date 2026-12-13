from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation, ROUND_HALF_EVEN, localcontext
from enum import Enum
from hashlib import sha256
import json
import re

CURRENCY_CODE = "SIM"
MINOR_UNIT_EXPONENT = 2
MINOR_UNITS_PER_SIM = 10**MINOR_UNIT_EXPONENT
ROUNDING_POLICY_VERSION = "half-even-v1"
CALCULATION_VERSION = "settlement-v1"

_PRICE_PATTERN = re.compile(r"\d+(?:\.\d+)?\Z")


class SettlementInputError(ValueError):
    """Raised when an input violates the settlement contract."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


class SettlementHeldError(ValueError):
    """Raised when a held settlement is incorrectly submitted for posting."""


class IdempotencyConflict(ValueError):
    """Raised when an idempotency key or settlement revision is reused."""


class JournalInvariantError(ValueError):
    """Raised when a journal transaction is invalid or unbalanced."""


class SettlementStatus(str, Enum):
    READY = "ready"
    HELD = "held"


@dataclass(frozen=True, slots=True)
class Award:
    allocation_id: str
    interval_id: str
    buyer_id: str
    seller_id: str
    offered_wh: int
    awarded_wh: int
    price_per_kwh: str
    award_revision: int


@dataclass(frozen=True, slots=True)
class MeterReading:
    reading_id: str
    interval_id: str
    participant_id: str
    revision: int
    peer_import_wh: int
    peer_export_wh: int
    utility_import_wh: int
    final: bool = True
    disputed: bool = False


@dataclass(frozen=True, slots=True)
class FeeAssessment:
    fee_id: str
    allocation_id: str
    payer_id: str
    amount_minor: int
    policy_version: str


@dataclass(frozen=True, slots=True)
class AllocationSettlement:
    allocation_id: str
    buyer_id: str
    seller_id: str
    awarded_wh: int
    matched_wh: int
    unmatched_award_wh: int


@dataclass(frozen=True, slots=True)
class EnergyVariance:
    participant_id: str
    source: str
    quantity_wh: int
    reason: str
    allocation_id: str | None = None


@dataclass(frozen=True, slots=True)
class SettlementIssue:
    code: str
    message: str
    participant_id: str | None = None


@dataclass(frozen=True, slots=True)
class JournalLine:
    line_id: str
    kind: str
    account: str
    participant_id: str | None
    debit_minor: int
    credit_minor: int
    energy_wh: int
    source_ids: tuple[str, ...]
    currency_code: str = CURRENCY_CODE


@dataclass(frozen=True, slots=True)
class JournalTransaction:
    transaction_id: str
    settlement_id: str
    settlement_revision: int
    interval_id: str
    idempotency_key: str
    input_hash: str
    kind: str
    lines: tuple[JournalLine, ...]
    source_references: tuple[str, ...]
    peer_price_per_kwh: str | None
    utility_price_per_kwh: str
    utility_tariff_version: str
    award_revision: int | None
    calculation_version: str
    rounding_policy_version: str
    reverses_transaction_id: str | None = None
    adjusts_transaction_id: str | None = None


@dataclass(frozen=True, slots=True)
class SettlementResult:
    settlement_id: str
    settlement_revision: int
    interval_id: str
    award_revision: int | None
    source_references: tuple[str, ...]
    status: SettlementStatus
    input_hash: str
    currency_code: str
    calculation_version: str
    rounding_policy_version: str
    peer_price_per_kwh: str | None
    utility_price_per_kwh: str
    utility_tariff_version: str
    allocations: tuple[AllocationSettlement, ...]
    variances: tuple[EnergyVariance, ...]
    issues: tuple[SettlementIssue, ...]
    matched_peer_wh: int
    peer_gross_minor: int
    utility_fallback_wh: int
    utility_gross_minor: int
    fee_total_minor: int
    lines: tuple[JournalLine, ...]


@dataclass(frozen=True, slots=True)
class StatementLine:
    transaction_id: str
    settlement_id: str
    transaction_kind: str
    line_id: str
    kind: str
    account: str
    debit_minor: int
    credit_minor: int
    energy_wh: int
    source_ids: tuple[str, ...]
    currency_code: str


@dataclass(frozen=True, slots=True)
class ParticipantStatement:
    participant_id: str
    currency_code: str
    lines: tuple[StatementLine, ...]
    total_debits_minor: int
    total_credits_minor: int
    net_debit_minor: int


def calculate_settlement(
    *,
    settlement_id: str,
    settlement_revision: int,
    interval_id: str,
    awards: Sequence[Award],
    meter_readings: Sequence[MeterReading],
    utility_price_per_kwh: str,
    utility_tariff_version: str,
    fee_assessments: Sequence[FeeAssessment] = (),
) -> SettlementResult:
    """Reconcile a simulated interval and return balanced, unposted ledger lines."""
    _require_id("settlement_id", settlement_id)
    _require_id("interval_id", interval_id)
    _require_positive_int("settlement_revision", settlement_revision)
    award_items = _require_sequence("awards", awards, Award)
    reading_items = _require_sequence("meter_readings", meter_readings, MeterReading)
    fee_items = _require_sequence("fee_assessments", fee_assessments, FeeAssessment)

    utility_rate = _parse_rate("utility_price_per_kwh", utility_price_per_kwh)
    _require_id("utility_tariff_version", utility_tariff_version)
    _validate_awards(interval_id, award_items)
    readings_by_participant = _validate_readings(interval_id, reading_items)
    _validate_fees(award_items, fee_items)
    input_hash = _input_hash(
        settlement_id=settlement_id,
        settlement_revision=settlement_revision,
        interval_id=interval_id,
        awards=award_items,
        meter_readings=reading_items,
        utility_price_per_kwh=utility_price_per_kwh,
        utility_tariff_version=utility_tariff_version,
        fee_assessments=fee_items,
    )
    award_revision = award_items[0].award_revision if award_items else None
    source_references = _source_references(
        award_items, reading_items, fee_items, utility_tariff_version
    )

    required_participants = {
        participant_id
        for award in award_items
        for participant_id in (award.buyer_id, award.seller_id)
    }
    required_participants.update(fee.payer_id for fee in fee_items)
    required_participants.update(readings_by_participant)
    missing = sorted(required_participants - readings_by_participant.keys())
    issues = [
        SettlementIssue("meter_missing", "Required simulated meter reading is missing.", participant_id)
        for participant_id in missing
    ]
    for participant_id in sorted(required_participants & readings_by_participant.keys()):
        reading = readings_by_participant[participant_id]
        if not reading.final:
            issues.append(
                SettlementIssue("meter_not_final", "Meter reading is not final.", participant_id)
            )
        if reading.disputed:
            issues.append(
                SettlementIssue("meter_disputed", "Meter reading is disputed.", participant_id)
            )
    if not issues:
        issues.extend(_ambiguous_capacity_issues(award_items, readings_by_participant))

    if issues:
        return SettlementResult(
            settlement_id=settlement_id,
            settlement_revision=settlement_revision,
            interval_id=interval_id,
            award_revision=award_revision,
            source_references=source_references,
            status=SettlementStatus.HELD,
            input_hash=input_hash,
            currency_code=CURRENCY_CODE,
            calculation_version=CALCULATION_VERSION,
            rounding_policy_version=ROUNDING_POLICY_VERSION,
            peer_price_per_kwh=award_items[0].price_per_kwh if award_items else None,
            utility_price_per_kwh=utility_price_per_kwh,
            utility_tariff_version=utility_tariff_version,
            allocations=(),
            variances=(),
            issues=tuple(issues),
            matched_peer_wh=0,
            peer_gross_minor=0,
            utility_fallback_wh=0,
            utility_gross_minor=0,
            fee_total_minor=0,
            lines=(),
        )

    allocation_results, variances = _match_awards(
        award_items, readings_by_participant
    )
    matched_peer_wh = sum(item.matched_wh for item in allocation_results)
    peer_rate = _uniform_peer_rate(award_items)
    peer_gross_minor = (
        _minor_for_wh(matched_peer_wh, peer_rate) if matched_peer_wh else 0
    )
    lines = list(
        _peer_lines(
            settlement_id,
            settlement_revision,
            allocation_results,
            peer_gross_minor,
            reading_items,
        )
    )

    utility_weights = {
        reading.participant_id: reading.utility_import_wh
        for reading in reading_items
        if reading.utility_import_wh > 0
    }
    utility_fallback_wh = sum(utility_weights.values())
    utility_gross_minor = (
        _minor_for_wh(utility_fallback_wh, utility_rate)
        if utility_fallback_wh
        else 0
    )
    lines.extend(
        _utility_lines(
            settlement_id,
            settlement_revision,
            utility_weights,
            utility_gross_minor,
            reading_items,
        )
    )

    fee_total_minor = sum(fee.amount_minor for fee in fee_items)
    lines.extend(
        _fee_lines(settlement_id, settlement_revision, fee_items)
    )
    _assert_balanced_lines(lines)

    return SettlementResult(
        settlement_id=settlement_id,
        settlement_revision=settlement_revision,
        interval_id=interval_id,
        award_revision=award_revision,
        source_references=source_references,
        status=SettlementStatus.READY,
        input_hash=input_hash,
        currency_code=CURRENCY_CODE,
        calculation_version=CALCULATION_VERSION,
        rounding_policy_version=ROUNDING_POLICY_VERSION,
        peer_price_per_kwh=award_items[0].price_per_kwh if award_items else None,
        utility_price_per_kwh=utility_price_per_kwh,
        utility_tariff_version=utility_tariff_version,
        allocations=allocation_results,
        variances=variances,
        issues=(),
        matched_peer_wh=matched_peer_wh,
        peer_gross_minor=peer_gross_minor,
        utility_fallback_wh=utility_fallback_wh,
        utility_gross_minor=utility_gross_minor,
        fee_total_minor=fee_total_minor,
        lines=tuple(lines),
    )


def append_settlement(
    journal: Sequence[JournalTransaction],
    result: SettlementResult,
    idempotency_key: str,
) -> tuple[JournalTransaction, ...]:
    """Append a ready settlement once; an identical retry is a no-op."""
    journal_items = _require_sequence("journal", journal, JournalTransaction)
    _require_id("idempotency_key", idempotency_key)
    if result.status is not SettlementStatus.READY:
        raise SettlementHeldError("A held settlement cannot be posted.")

    existing = _existing_idempotent(journal_items, idempotency_key, result.input_hash)
    if existing is not None:
        return journal_items

    same_revision = [
        transaction
        for transaction in journal_items
        if transaction.kind == "settlement"
        and transaction.settlement_id == result.settlement_id
        and transaction.settlement_revision == result.settlement_revision
    ]
    if same_revision:
        raise IdempotencyConflict(
            "Settlement ID and revision already have a different journal transaction."
        )

    transaction_id = _stable_id(
        "settlement",
        result.settlement_id,
        result.settlement_revision,
        idempotency_key,
    )
    transaction = JournalTransaction(
        transaction_id=transaction_id,
        settlement_id=result.settlement_id,
        settlement_revision=result.settlement_revision,
        interval_id=result.interval_id,
        idempotency_key=idempotency_key,
        input_hash=result.input_hash,
        kind="settlement",
        lines=result.lines,
        source_references=result.source_references,
        peer_price_per_kwh=result.peer_price_per_kwh,
        utility_price_per_kwh=result.utility_price_per_kwh,
        utility_tariff_version=result.utility_tariff_version,
        award_revision=result.award_revision,
        calculation_version=result.calculation_version,
        rounding_policy_version=result.rounding_policy_version,
    )
    _validate_new_transaction(journal_items, transaction)
    return journal_items + (transaction,)


def append_reversal(
    journal: Sequence[JournalTransaction],
    *,
    transaction_id: str,
    idempotency_key: str,
) -> tuple[JournalTransaction, ...]:
    """Append an exact linked reversal without modifying the original transaction."""
    journal_items = _require_sequence("journal", journal, JournalTransaction)
    _require_id("transaction_id", transaction_id)
    _require_id("idempotency_key", idempotency_key)
    original = _find_transaction(journal_items, transaction_id)
    if original.kind == "reversal":
        raise JournalInvariantError("A reversal transaction cannot itself be reversed.")

    reversal_hash = _hash_json(
        {"operation": "reversal", "transaction_id": original.transaction_id}
    )
    existing = _existing_idempotent(journal_items, idempotency_key, reversal_hash)
    if existing is not None:
        return journal_items
    if any(
        item.reverses_transaction_id == original.transaction_id
        for item in journal_items
    ):
        raise JournalInvariantError("The transaction already has an exact reversal.")

    reversal_lines = tuple(
        JournalLine(
            line_id=_stable_id("reversal-line", idempotency_key, line.line_id),
            kind=f"reversal:{line.kind}",
            account=line.account,
            participant_id=line.participant_id,
            debit_minor=line.credit_minor,
            credit_minor=line.debit_minor,
            energy_wh=-line.energy_wh,
            source_ids=tuple(sorted(set(line.source_ids + (line.line_id,)))),
            currency_code=line.currency_code,
        )
        for line in original.lines
    )
    revision = max(
        item.settlement_revision
        for item in journal_items
        if item.settlement_id == original.settlement_id
    ) + 1
    reversal = JournalTransaction(
        transaction_id=_stable_id("reversal", original.transaction_id, idempotency_key),
        settlement_id=original.settlement_id,
        settlement_revision=revision,
        interval_id=original.interval_id,
        idempotency_key=idempotency_key,
        input_hash=reversal_hash,
        kind="reversal",
        lines=reversal_lines,
        source_references=tuple(sorted(set(original.source_references))),
        peer_price_per_kwh=original.peer_price_per_kwh,
        utility_price_per_kwh=original.utility_price_per_kwh,
        utility_tariff_version=original.utility_tariff_version,
        award_revision=original.award_revision,
        calculation_version=original.calculation_version,
        rounding_policy_version=original.rounding_policy_version,
        reverses_transaction_id=original.transaction_id,
    )
    _validate_new_transaction(journal_items, reversal)
    return journal_items + (reversal,)


def append_adjustment(
    journal: Sequence[JournalTransaction],
    *,
    transaction_id: str,
    idempotency_key: str,
    lines: Sequence[JournalLine],
) -> tuple[JournalTransaction, ...]:
    """Append balanced delta lines linked to an earlier transaction."""
    journal_items = _require_sequence("journal", journal, JournalTransaction)
    line_items = _require_sequence("lines", lines, JournalLine)
    _require_id("transaction_id", transaction_id)
    _require_id("idempotency_key", idempotency_key)
    if not line_items:
        raise JournalInvariantError("An adjustment must contain at least one journal line.")
    original = _find_transaction(journal_items, transaction_id)
    adjustment_hash = _hash_json(
        {
            "operation": "adjustment",
            "transaction_id": original.transaction_id,
            "lines": [_line_payload(line) for line in line_items],
        }
    )
    existing = _existing_idempotent(journal_items, idempotency_key, adjustment_hash)
    if existing is not None:
        return journal_items

    revision = max(
        item.settlement_revision
        for item in journal_items
        if item.settlement_id == original.settlement_id
    ) + 1
    adjustment = JournalTransaction(
        transaction_id=_stable_id("adjustment", original.transaction_id, idempotency_key),
        settlement_id=original.settlement_id,
        settlement_revision=revision,
        interval_id=original.interval_id,
        idempotency_key=idempotency_key,
        input_hash=adjustment_hash,
        kind="adjustment",
        lines=line_items,
        source_references=tuple(sorted(set(original.source_references))),
        peer_price_per_kwh=original.peer_price_per_kwh,
        utility_price_per_kwh=original.utility_price_per_kwh,
        utility_tariff_version=original.utility_tariff_version,
        award_revision=original.award_revision,
        calculation_version=original.calculation_version,
        rounding_policy_version=original.rounding_policy_version,
        adjusts_transaction_id=original.transaction_id,
    )
    _validate_new_transaction(journal_items, adjustment)
    return journal_items + (adjustment,)


def build_statement(
    journal: Sequence[JournalTransaction], participant_id: str
) -> ParticipantStatement:
    """Build a deterministic participant statement from immutable journal lines."""
    journal_items = _require_sequence("journal", journal, JournalTransaction)
    _require_id("participant_id", participant_id)
    statement_lines = tuple(
        StatementLine(
            transaction_id=transaction.transaction_id,
            settlement_id=transaction.settlement_id,
            transaction_kind=transaction.kind,
            line_id=line.line_id,
            kind=line.kind,
            account=line.account,
            debit_minor=line.debit_minor,
            credit_minor=line.credit_minor,
            energy_wh=line.energy_wh,
            source_ids=line.source_ids,
            currency_code=line.currency_code,
        )
        for transaction in journal_items
        for line in transaction.lines
        if line.participant_id == participant_id
    )
    debits = sum(line.debit_minor for line in statement_lines)
    credits = sum(line.credit_minor for line in statement_lines)
    return ParticipantStatement(
        participant_id=participant_id,
        currency_code=CURRENCY_CODE,
        lines=statement_lines,
        total_debits_minor=debits,
        total_credits_minor=credits,
        net_debit_minor=debits - credits,
    )


def _validate_awards(interval_id: str, awards: tuple[Award, ...]) -> None:
    allocation_ids: set[str] = set()
    peer_rates: list[Decimal] = []
    for award in awards:
        _require_id("allocation_id", award.allocation_id)
        _require_id("buyer_id", award.buyer_id)
        _require_id("seller_id", award.seller_id)
        if award.allocation_id in allocation_ids:
            raise SettlementInputError(
                "duplicate_allocation", f"Duplicate allocation ID: {award.allocation_id}"
            )
        allocation_ids.add(award.allocation_id)
        if award.interval_id != interval_id:
            raise SettlementInputError(
                "interval_mismatch", "All awards must belong to the requested interval."
            )
        if award.buyer_id == award.seller_id:
            raise SettlementInputError(
                "self_allocation", "Buyer and seller must be different participants."
            )
        _require_nonnegative_int("offered_wh", award.offered_wh)
        _require_nonnegative_int("awarded_wh", award.awarded_wh)
        _require_positive_int("award_revision", award.award_revision)
        if award.awarded_wh > award.offered_wh:
            raise SettlementInputError(
                "award_exceeds_offer", "Awarded Wh cannot exceed offered Wh."
            )
        peer_rates.append(_parse_rate("price_per_kwh", award.price_per_kwh))
    if peer_rates and any(rate != peer_rates[0] for rate in peer_rates[1:]):
        raise SettlementInputError(
            "non_uniform_peer_price",
            "All community allocations in an interval must use one peer price.",
        )
    award_revisions = {award.award_revision for award in awards}
    if len(award_revisions) > 1:
        raise SettlementInputError(
            "mixed_award_revision",
            "All community allocations in an interval must use one award revision.",
        )


def _validate_readings(
    interval_id: str, readings: tuple[MeterReading, ...]
) -> dict[str, MeterReading]:
    by_participant: dict[str, MeterReading] = {}
    reading_ids: set[str] = set()
    for reading in readings:
        _require_id("reading_id", reading.reading_id)
        _require_id("participant_id", reading.participant_id)
        if reading.reading_id in reading_ids:
            raise SettlementInputError(
                "duplicate_reading", f"Duplicate reading ID: {reading.reading_id}"
            )
        if reading.participant_id in by_participant:
            raise SettlementInputError(
                "duplicate_participant_reading",
                f"More than one reading supplied for {reading.participant_id}.",
            )
        reading_ids.add(reading.reading_id)
        by_participant[reading.participant_id] = reading
        if reading.interval_id != interval_id:
            raise SettlementInputError(
                "interval_mismatch", "All meter readings must belong to the requested interval."
            )
        _require_positive_int("meter revision", reading.revision)
        _require_nonnegative_int("peer_import_wh", reading.peer_import_wh)
        _require_nonnegative_int("peer_export_wh", reading.peer_export_wh)
        _require_nonnegative_int("utility_import_wh", reading.utility_import_wh)
        if type(reading.final) is not bool or type(reading.disputed) is not bool:
            raise SettlementInputError(
                "invalid_meter_status", "Meter final and disputed flags must be booleans."
            )
    return by_participant


def _validate_fees(
    awards: tuple[Award, ...],
    fees: tuple[FeeAssessment, ...],
) -> None:
    awards_by_id = {award.allocation_id: award for award in awards}
    fee_ids: set[str] = set()
    for fee in fees:
        _require_id("fee_id", fee.fee_id)
        _require_id("fee allocation_id", fee.allocation_id)
        _require_id("fee payer_id", fee.payer_id)
        _require_id("policy_version", fee.policy_version)
        _require_nonnegative_int("fee amount_minor", fee.amount_minor)
        if fee.fee_id in fee_ids:
            raise SettlementInputError("duplicate_fee", f"Duplicate fee ID: {fee.fee_id}")
        fee_ids.add(fee.fee_id)
        award = awards_by_id.get(fee.allocation_id)
        if award is None:
            raise SettlementInputError(
                "unknown_fee_allocation",
                f"Fee references unknown allocation: {fee.allocation_id}",
            )
        if fee.payer_id not in (award.buyer_id, award.seller_id):
            raise SettlementInputError(
                "invalid_fee_payer",
                "A fee payer must be a buyer or seller on its referenced allocation.",
            )


def _ambiguous_capacity_issues(
    awards: tuple[Award, ...], readings: Mapping[str, MeterReading]
) -> list[SettlementIssue]:
    buyer_awards: dict[str, list[Award]] = {}
    seller_awards: dict[str, list[Award]] = {}
    for award in awards:
        if award.awarded_wh == 0:
            continue
        buyer_awards.setdefault(award.buyer_id, []).append(award)
        seller_awards.setdefault(award.seller_id, []).append(award)

    issues: list[SettlementIssue] = []
    for participant_id, participant_awards in sorted(buyer_awards.items()):
        reading = readings[participant_id]
        awarded_wh = sum(item.awarded_wh for item in participant_awards)
        if len(participant_awards) > 1 and reading.peer_import_wh < awarded_wh:
            issues.append(
                SettlementIssue(
                    "ambiguous_meter_capacity",
                    "Participant import is below multiple awards; allocation-level "
                    "delivery cannot be determined fairly from aggregate meter evidence.",
                    participant_id,
                )
            )
    for participant_id, participant_awards in sorted(seller_awards.items()):
        reading = readings[participant_id]
        awarded_wh = sum(item.awarded_wh for item in participant_awards)
        if len(participant_awards) > 1 and reading.peer_export_wh < awarded_wh:
            issues.append(
                SettlementIssue(
                    "ambiguous_meter_capacity",
                    "Participant export is below multiple awards; allocation-level "
                    "delivery cannot be determined fairly from aggregate meter evidence.",
                    participant_id,
                )
            )
    return issues


def _match_awards(
    awards: tuple[Award, ...], readings: Mapping[str, MeterReading]
) -> tuple[tuple[AllocationSettlement, ...], tuple[EnergyVariance, ...]]:
    remaining_import = {
        participant_id: reading.peer_import_wh
        for participant_id, reading in readings.items()
    }
    remaining_export = {
        participant_id: reading.peer_export_wh
        for participant_id, reading in readings.items()
    }
    buyer_matched: dict[str, int] = {}
    seller_matched: dict[str, int] = {}
    outcomes: list[AllocationSettlement] = []
    variances: list[EnergyVariance] = []

    for award in sorted(awards, key=lambda item: item.allocation_id):
        matched_wh = min(
            award.awarded_wh,
            remaining_import.get(award.buyer_id, 0),
            remaining_export.get(award.seller_id, 0),
        )
        remaining_import[award.buyer_id] = (
            remaining_import.get(award.buyer_id, 0) - matched_wh
        )
        remaining_export[award.seller_id] = (
            remaining_export.get(award.seller_id, 0) - matched_wh
        )
        buyer_matched[award.buyer_id] = (
            buyer_matched.get(award.buyer_id, 0) + matched_wh
        )
        seller_matched[award.seller_id] = (
            seller_matched.get(award.seller_id, 0) + matched_wh
        )
        unmatched_award = award.awarded_wh - matched_wh
        outcomes.append(
            AllocationSettlement(
                allocation_id=award.allocation_id,
                buyer_id=award.buyer_id,
                seller_id=award.seller_id,
                awarded_wh=award.awarded_wh,
                matched_wh=matched_wh,
                unmatched_award_wh=unmatched_award,
            )
        )
        if unmatched_award:
            variances.append(
                EnergyVariance(
                    participant_id=award.buyer_id,
                    source="award",
                    quantity_wh=unmatched_award,
                    reason="awarded_energy_not_metered",
                    allocation_id=award.allocation_id,
                )
            )

    for participant_id, reading in sorted(readings.items()):
        unmatched_import = reading.peer_import_wh - buyer_matched.get(participant_id, 0)
        unmatched_export = reading.peer_export_wh - seller_matched.get(participant_id, 0)
        if unmatched_import:
            variances.append(
                EnergyVariance(
                    participant_id=participant_id,
                    source="peer_import",
                    quantity_wh=unmatched_import,
                    reason="metered_peer_import_not_awarded",
                )
            )
        if unmatched_export:
            variances.append(
                EnergyVariance(
                    participant_id=participant_id,
                    source="peer_export",
                    quantity_wh=unmatched_export,
                    reason="metered_peer_export_not_awarded",
                )
            )
    return tuple(outcomes), tuple(variances)


def _peer_lines(
    settlement_id: str,
    revision: int,
    allocations: tuple[AllocationSettlement, ...],
    gross_minor: int,
    readings: tuple[MeterReading, ...],
) -> tuple[JournalLine, ...]:
    if gross_minor == 0:
        return ()
    buyer_weights: dict[str, int] = {}
    seller_weights: dict[str, int] = {}
    buyer_sources: dict[str, set[str]] = {}
    seller_sources: dict[str, set[str]] = {}
    for allocation in allocations:
        if not allocation.matched_wh:
            continue
        buyer_weights[allocation.buyer_id] = (
            buyer_weights.get(allocation.buyer_id, 0) + allocation.matched_wh
        )
        seller_weights[allocation.seller_id] = (
            seller_weights.get(allocation.seller_id, 0) + allocation.matched_wh
        )
        buyer_sources.setdefault(allocation.buyer_id, set()).add(allocation.allocation_id)
        seller_sources.setdefault(allocation.seller_id, set()).add(allocation.allocation_id)

    buyer_amounts = _apportion_minor(gross_minor, buyer_weights)
    seller_amounts = _apportion_minor(gross_minor, seller_weights)
    reading_ids = {reading.participant_id: reading.reading_id for reading in readings}
    lines: list[JournalLine] = []
    for participant_id, amount in sorted(buyer_amounts.items()):
        if amount == 0:
            continue
        source_ids = buyer_sources[participant_id] | {reading_ids[participant_id]}
        energy_wh = buyer_weights[participant_id]
        lines.append(
            _make_line(
                settlement_id,
                revision,
                kind="peer_energy_charge",
                account="buyer_peer_energy_charge",
                participant_id=participant_id,
                debit_minor=amount,
                credit_minor=0,
                energy_wh=energy_wh,
                source_ids=source_ids,
            )
        )
    for participant_id, amount in sorted(seller_amounts.items()):
        if amount == 0:
            continue
        source_ids = seller_sources[participant_id] | {reading_ids[participant_id]}
        energy_wh = seller_weights[participant_id]
        lines.append(
            _make_line(
                settlement_id,
                revision,
                kind="peer_energy_proceeds",
                account="seller_peer_proceeds_payable",
                participant_id=participant_id,
                debit_minor=0,
                credit_minor=amount,
                energy_wh=energy_wh,
                source_ids=source_ids,
            )
        )
    lines.sort(key=lambda line: (line.kind, line.participant_id or "", line.line_id))
    return tuple(lines)


def _utility_lines(
    settlement_id: str,
    revision: int,
    weights: Mapping[str, int],
    gross_minor: int,
    readings: tuple[MeterReading, ...],
) -> tuple[JournalLine, ...]:
    if gross_minor == 0:
        return ()
    amounts = _apportion_minor(gross_minor, weights)
    reading_ids = {reading.participant_id: reading.reading_id for reading in readings}
    lines: list[JournalLine] = []
    for participant_id, amount in sorted(amounts.items()):
        if amount == 0:
            continue
        lines.append(
            _make_line(
                settlement_id,
                revision,
                kind="utility_fallback_charge",
                account="buyer_utility_fallback_charge",
                participant_id=participant_id,
                debit_minor=amount,
                credit_minor=0,
                energy_wh=weights[participant_id],
                source_ids={reading_ids[participant_id]},
            )
        )
    total_wh = sum(weights.values())
    source_ids = set(reading_ids[participant_id] for participant_id in weights)
    lines.append(
        _make_line(
            settlement_id,
            revision,
            kind="utility_provider_payable",
            account="simulated_utility_provider_payable",
            participant_id=None,
            debit_minor=0,
            credit_minor=gross_minor,
            energy_wh=total_wh,
            source_ids=source_ids,
        )
    )
    lines.sort(key=lambda line: (line.kind, line.participant_id or "", line.line_id))
    return tuple(lines)


def _fee_lines(
    settlement_id: str,
    revision: int,
    fees: tuple[FeeAssessment, ...],
) -> tuple[JournalLine, ...]:
    lines: list[JournalLine] = []
    for fee in sorted(fees, key=lambda item: item.fee_id):
        if fee.amount_minor == 0:
            continue
        sources = {fee.fee_id, fee.allocation_id, fee.policy_version}
        lines.append(
            _make_line(
                settlement_id,
                revision,
                kind="platform_fee_charge",
                account="participant_platform_fee_charge",
                participant_id=fee.payer_id,
                debit_minor=fee.amount_minor,
                credit_minor=0,
                energy_wh=0,
                source_ids=sources,
            )
        )
        lines.append(
            _make_line(
                settlement_id,
                revision,
                kind="platform_fee_revenue",
                account="simulated_platform_fee_revenue",
                participant_id=None,
                debit_minor=0,
                credit_minor=fee.amount_minor,
                energy_wh=0,
                source_ids=sources,
            )
        )
    lines.sort(key=lambda line: (line.kind, line.participant_id or "", line.line_id))
    return tuple(lines)


def _apportion_minor(total_minor: int, weights: Mapping[str, int]) -> dict[str, int]:
    _require_nonnegative_int("total_minor", total_minor)
    positive = {key: value for key, value in weights.items() if value > 0}
    if total_minor == 0:
        return {key: 0 for key in positive}
    total_weight = sum(positive.values())
    if total_weight <= 0:
        raise JournalInvariantError("Cannot allocate money without positive energy weights.")
    shares: dict[str, int] = {}
    remainders: dict[str, int] = {}
    for key, weight in positive.items():
        shares[key], remainders[key] = divmod(total_minor * weight, total_weight)
    residue = total_minor - sum(shares.values())
    for key in sorted(positive, key=lambda item: (-remainders[item], item))[:residue]:
        shares[key] += 1
    return shares


def _minor_for_wh(energy_wh: int, rate: Decimal) -> int:
    _require_nonnegative_int("energy_wh", energy_wh)
    exponent = rate.as_tuple().exponent
    precision = max(
        28,
        len(rate.as_tuple().digits) + len(str(max(energy_wh, 1))) + abs(exponent) + 8,
    )
    with localcontext() as context:
        context.prec = precision
        amount_minor = (
            rate * Decimal(energy_wh) * Decimal(MINOR_UNITS_PER_SIM) / Decimal(1000)
        ).quantize(Decimal("1"), rounding=ROUND_HALF_EVEN)
    return int(amount_minor)


def _uniform_peer_rate(awards: tuple[Award, ...]) -> Decimal:
    if not awards:
        return Decimal("0")
    return _parse_rate("price_per_kwh", awards[0].price_per_kwh)


def _parse_rate(name: str, value: str) -> Decimal:
    if type(value) is not str or not value or len(value) > 128:
        raise SettlementInputError(
            "invalid_price", f"{name} must be a decimal string of at most 128 characters."
        )
    if not _PRICE_PATTERN.fullmatch(value):
        raise SettlementInputError(
            "invalid_price", f"{name} must be a non-negative plain decimal string."
        )
    try:
        rate = Decimal(value)
    except InvalidOperation as error:
        raise SettlementInputError("invalid_price", f"{name} is not a valid decimal.") from error
    if not rate.is_finite() or rate < 0:
        raise SettlementInputError("invalid_price", f"{name} must be finite and non-negative.")
    return rate


def _make_line(
    settlement_id: str,
    revision: int,
    *,
    kind: str,
    account: str,
    participant_id: str | None,
    debit_minor: int,
    credit_minor: int,
    energy_wh: int,
    source_ids: set[str],
) -> JournalLine:
    sources = tuple(sorted(source_ids))
    line_id = _stable_id(
        "line", settlement_id, revision, kind, account, participant_id, sources
    )
    return JournalLine(
        line_id=line_id,
        kind=kind,
        account=account,
        participant_id=participant_id,
        debit_minor=debit_minor,
        credit_minor=credit_minor,
        energy_wh=energy_wh,
        source_ids=sources,
    )


def _validate_new_transaction(
    journal: tuple[JournalTransaction, ...], transaction: JournalTransaction
) -> None:
    if any(item.transaction_id == transaction.transaction_id for item in journal):
        raise JournalInvariantError("Transaction ID already exists.")
    existing_line_ids = {
        line.line_id for item in journal for line in item.lines
    }
    if any(line.line_id in existing_line_ids for line in transaction.lines):
        raise JournalInvariantError("Journal line ID already exists.")
    _assert_balanced_lines(transaction.lines)


def _assert_balanced_lines(lines: Sequence[JournalLine]) -> None:
    debits = 0
    credits = 0
    line_ids: set[str] = set()
    for line in lines:
        _require_id("line_id", line.line_id)
        _require_id("line kind", line.kind)
        _require_id("line account", line.account)
        if line.participant_id is not None:
            _require_id("line participant_id", line.participant_id)
        if type(line.debit_minor) is not int or line.debit_minor < 0:
            raise JournalInvariantError("Journal debits must be non-negative integer minor units.")
        if type(line.credit_minor) is not int or line.credit_minor < 0:
            raise JournalInvariantError("Journal credits must be non-negative integer minor units.")
        if line.debit_minor and line.credit_minor:
            raise JournalInvariantError("A journal line cannot be both a debit and a credit.")
        if type(line.energy_wh) is not int:
            raise JournalInvariantError("Journal energy must be integer Wh.")
        if not isinstance(line.source_ids, tuple) or any(
            type(source_id) is not str or not source_id for source_id in line.source_ids
        ):
            raise JournalInvariantError("Journal source IDs must be a tuple of non-empty strings.")
        if line.currency_code != CURRENCY_CODE:
            raise JournalInvariantError(f"Only {CURRENCY_CODE} is supported.")
        if line.line_id in line_ids:
            raise JournalInvariantError("Journal line IDs must be unique within a transaction.")
        line_ids.add(line.line_id)
        debits += line.debit_minor
        credits += line.credit_minor
    if debits != credits:
        raise JournalInvariantError(
            f"Journal transaction is unbalanced: debits={debits}, credits={credits}."
        )


def _existing_idempotent(
    journal: tuple[JournalTransaction, ...], key: str, input_hash: str
) -> JournalTransaction | None:
    matches = [item for item in journal if item.idempotency_key == key]
    if len(matches) > 1:
        raise JournalInvariantError("Journal contains duplicate idempotency keys.")
    if not matches:
        return None
    if matches[0].input_hash != input_hash:
        raise IdempotencyConflict("Idempotency key was reused with different input.")
    return matches[0]


def _find_transaction(
    journal: tuple[JournalTransaction, ...], transaction_id: str
) -> JournalTransaction:
    matches = [item for item in journal if item.transaction_id == transaction_id]
    if len(matches) != 1:
        raise JournalInvariantError(f"Transaction not found uniquely: {transaction_id}")
    return matches[0]


def _require_sequence(name: str, value: Sequence, item_type: type) -> tuple:
    if isinstance(value, (str, bytes)) or not isinstance(value, Sequence):
        raise SettlementInputError("invalid_sequence", f"{name} must be a sequence.")
    items = tuple(value)
    if any(not isinstance(item, item_type) for item in items):
        raise SettlementInputError(
            "invalid_sequence_item", f"Every item in {name} must be {item_type.__name__}."
        )
    return items


def _require_id(name: str, value: str) -> None:
    if type(value) is not str or not value.strip():
        raise SettlementInputError("invalid_id", f"{name} must be a non-empty string.")


def _require_nonnegative_int(name: str, value: int) -> None:
    if type(value) is not int or value < 0:
        raise SettlementInputError("invalid_integer", f"{name} must be a non-negative integer.")


def _require_positive_int(name: str, value: int) -> None:
    if type(value) is not int or value <= 0:
        raise SettlementInputError("invalid_integer", f"{name} must be a positive integer.")


def _input_hash(
    *,
    settlement_id: str,
    settlement_revision: int,
    interval_id: str,
    awards: tuple[Award, ...],
    meter_readings: tuple[MeterReading, ...],
    utility_price_per_kwh: str,
    utility_tariff_version: str,
    fee_assessments: tuple[FeeAssessment, ...],
) -> str:
    payload = {
        "operation": "settlement",
        "calculation_version": CALCULATION_VERSION,
        "settlement_id": settlement_id,
        "settlement_revision": settlement_revision,
        "interval_id": interval_id,
        "awards": [
            {
                "allocation_id": item.allocation_id,
                "interval_id": item.interval_id,
                "buyer_id": item.buyer_id,
                "seller_id": item.seller_id,
                "offered_wh": item.offered_wh,
                "awarded_wh": item.awarded_wh,
                "price_per_kwh": item.price_per_kwh,
                "award_revision": item.award_revision,
            }
            for item in sorted(awards, key=lambda item: item.allocation_id)
        ],
        "meter_readings": [
            {
                "reading_id": item.reading_id,
                "interval_id": item.interval_id,
                "participant_id": item.participant_id,
                "revision": item.revision,
                "peer_import_wh": item.peer_import_wh,
                "peer_export_wh": item.peer_export_wh,
                "utility_import_wh": item.utility_import_wh,
                "final": item.final,
                "disputed": item.disputed,
            }
            for item in sorted(meter_readings, key=lambda item: item.participant_id)
        ],
        "utility_price_per_kwh": utility_price_per_kwh,
        "utility_tariff_version": utility_tariff_version,
        "fee_assessments": [
            {
                "fee_id": item.fee_id,
                "allocation_id": item.allocation_id,
                "payer_id": item.payer_id,
                "amount_minor": item.amount_minor,
                "policy_version": item.policy_version,
            }
            for item in sorted(fee_assessments, key=lambda item: item.fee_id)
        ],
        "currency_code": CURRENCY_CODE,
        "minor_unit_exponent": MINOR_UNIT_EXPONENT,
        "rounding_policy_version": ROUNDING_POLICY_VERSION,
    }
    return _hash_json(payload)


def _source_references(
    awards: tuple[Award, ...],
    readings: tuple[MeterReading, ...],
    fees: tuple[FeeAssessment, ...],
    utility_tariff_version: str,
) -> tuple[str, ...]:
    references = {
        f"allocation:{award.allocation_id}:award-revision:{award.award_revision}"
        for award in awards
    }
    references.update(
        f"meter:{reading.reading_id}:revision:{reading.revision}"
        for reading in readings
    )
    references.update(f"fee:{fee.fee_id}:policy:{fee.policy_version}" for fee in fees)
    references.add(f"utility-tariff:{utility_tariff_version}")
    return tuple(sorted(references))


def _line_payload(line: JournalLine) -> dict[str, object]:
    return {
        "line_id": line.line_id,
        "kind": line.kind,
        "account": line.account,
        "participant_id": line.participant_id,
        "debit_minor": line.debit_minor,
        "credit_minor": line.credit_minor,
        "energy_wh": line.energy_wh,
        "source_ids": line.source_ids,
        "currency_code": line.currency_code,
    }


def _hash_json(payload: object) -> str:
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    return sha256(encoded.encode("utf-8")).hexdigest()


def _stable_id(*parts: object) -> str:
    return sha256(
        json.dumps(parts, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode(
            "utf-8"
        )
    ).hexdigest()
