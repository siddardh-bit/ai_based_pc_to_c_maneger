from dataclasses import replace
import unittest

from simulated_settlement import (
    Award,
    FeeAssessment,
    IdempotencyConflict,
    JournalInvariantError,
    JournalLine,
    MeterReading,
    SettlementHeldError,
    SettlementInputError,
    SettlementStatus,
    append_adjustment,
    append_reversal,
    append_settlement,
    build_statement,
    calculate_settlement,
)

INTERVAL = "2026-01-01T00:00:00Z"


def reading(
    participant_id: str,
    *,
    peer_import_wh: int = 0,
    peer_export_wh: int = 0,
    utility_import_wh: int = 0,
    final: bool = True,
    disputed: bool = False,
) -> MeterReading:
    return MeterReading(
        reading_id=f"reading-{participant_id}-v1",
        interval_id=INTERVAL,
        participant_id=participant_id,
        revision=1,
        peer_import_wh=peer_import_wh,
        peer_export_wh=peer_export_wh,
        utility_import_wh=utility_import_wh,
        final=final,
        disputed=disputed,
    )


def one_award(
    *,
    offered_wh: int = 1_000,
    awarded_wh: int = 1_000,
    price_per_kwh: str = "0.25",
) -> Award:
    return Award(
        allocation_id="allocation-1",
        interval_id=INTERVAL,
        buyer_id="buyer",
        seller_id="seller",
        offered_wh=offered_wh,
        awarded_wh=awarded_wh,
        price_per_kwh=price_per_kwh,
        award_revision=1,
    )


def one_settlement(
    *,
    awards: tuple[Award, ...] | None = None,
    readings: tuple[MeterReading, ...] | None = None,
    utility_price_per_kwh: str = "0.10",
    fees: tuple[FeeAssessment, ...] = (),
    settlement_id: str = "settlement-1",
    settlement_revision: int = 1,
):
    return calculate_settlement(
        settlement_id=settlement_id,
        settlement_revision=settlement_revision,
        interval_id=INTERVAL,
        awards=awards if awards is not None else (one_award(),),
        meter_readings=readings
        if readings is not None
        else (
            reading("buyer", peer_import_wh=1_000, utility_import_wh=500),
            reading("seller", peer_export_wh=1_000),
        ),
        utility_price_per_kwh=utility_price_per_kwh,
        utility_tariff_version="utility-tariff-v1",
        fee_assessments=fees,
    )


class SettlementTests(unittest.TestCase):
    def test_exact_peer_utility_and_fee_lines_balance(self) -> None:
        result = one_settlement(
            fees=(
                FeeAssessment(
                    fee_id="fee-1",
                    allocation_id="allocation-1",
                    payer_id="buyer",
                    amount_minor=7,
                    policy_version="fee-policy-v1",
                ),
            )
        )

        self.assertEqual(result.status, SettlementStatus.READY)
        self.assertEqual(result.currency_code, "SIM")
        self.assertEqual(result.matched_peer_wh, 1_000)
        self.assertEqual(result.peer_gross_minor, 25)
        self.assertEqual(result.utility_fallback_wh, 500)
        self.assertEqual(result.utility_gross_minor, 5)
        self.assertEqual(result.fee_total_minor, 7)
        self.assertEqual(
            sum(line.debit_minor for line in result.lines),
            sum(line.credit_minor for line in result.lines),
        )
        self.assertEqual(
            {line.kind for line in result.lines},
            {
                "peer_energy_charge",
                "peer_energy_proceeds",
                "utility_fallback_charge",
                "utility_provider_payable",
                "platform_fee_charge",
                "platform_fee_revenue",
            },
        )
        buyer = build_statement((), "buyer")
        self.assertEqual(buyer.net_debit_minor, 0)
        journal = append_settlement((), result, "request-1")
        buyer = build_statement(journal, "buyer")
        seller = build_statement(journal, "seller")
        self.assertEqual(buyer.total_debits_minor, 37)
        self.assertEqual(seller.total_credits_minor, 25)

    def test_peer_price_change_does_not_change_utility_amount(self) -> None:
        readings = (
            reading("buyer", peer_import_wh=1_000, utility_import_wh=500),
            reading("seller", peer_export_wh=1_000),
        )
        low_peer_price = one_settlement(
            awards=(one_award(price_per_kwh="0.25"),), readings=readings
        )
        high_peer_price = one_settlement(
            awards=(one_award(price_per_kwh="0.50"),), readings=readings
        )

        self.assertNotEqual(low_peer_price.peer_gross_minor, high_peer_price.peer_gross_minor)
        self.assertEqual(low_peer_price.utility_gross_minor, 5)
        self.assertEqual(high_peer_price.utility_gross_minor, 5)

    def test_partial_metered_delivery_leaves_award_variance_unbilled(self) -> None:
        result = one_settlement(
            readings=(
                reading("buyer", peer_import_wh=700),
                reading("seller", peer_export_wh=700),
            )
        )

        self.assertEqual(result.status, SettlementStatus.READY)
        self.assertEqual(result.allocations[0].matched_wh, 700)
        self.assertEqual(result.allocations[0].unmatched_award_wh, 300)
        self.assertIn(
            ("awarded_energy_not_metered", 300),
            {(item.reason, item.quantity_wh) for item in result.variances},
        )
        self.assertEqual(result.peer_gross_minor, 18)
        self.assertEqual(
            sum(line.debit_minor for line in result.lines if line.kind == "peer_energy_charge"),
            18,
        )

    def test_unmatched_metered_energy_is_reported_but_not_charged(self) -> None:
        result = one_settlement(
            readings=(
                reading("buyer", peer_import_wh=1_200),
                reading("seller", peer_export_wh=1_000),
            )
        )

        self.assertIn(
            ("metered_peer_import_not_awarded", 200),
            {(item.reason, item.quantity_wh) for item in result.variances},
        )
        self.assertEqual(result.peer_gross_minor, 25)
        self.assertEqual(
            sum(line.debit_minor for line in result.lines if line.kind == "peer_energy_charge"),
            25,
        )

    def test_missing_meter_evidence_holds_and_cannot_post(self) -> None:
        result = one_settlement(
            readings=(reading("buyer", peer_import_wh=1_000),)
        )

        self.assertEqual(result.status, SettlementStatus.HELD)
        self.assertEqual(result.lines, ())
        self.assertIn("meter_missing", {issue.code for issue in result.issues})
        with self.assertRaises(SettlementHeldError):
            append_settlement((), result, "request-held")

    def test_disputed_meter_evidence_holds_interval(self) -> None:
        result = one_settlement(
            readings=(
                reading("buyer", peer_import_wh=1_000, disputed=True),
                reading("seller", peer_export_wh=1_000),
            )
        )

        self.assertEqual(result.status, SettlementStatus.HELD)
        self.assertIn("meter_disputed", {issue.code for issue in result.issues})

    def test_nonfinal_utility_meter_evidence_holds_interval(self) -> None:
        result = one_settlement(
            awards=(),
            readings=(
                reading("utility-customer", utility_import_wh=500, final=False),
            ),
        )

        self.assertEqual(result.status, SettlementStatus.HELD)
        self.assertIn("meter_not_final", {issue.code for issue in result.issues})

    def test_ambiguous_multi_award_meter_shortfall_holds(self) -> None:
        awards = (
            Award("allocation-a", INTERVAL, "buyer-a", "seller", 1_000, 1_000, "0.25", 1),
            Award("allocation-b", INTERVAL, "buyer-b", "seller", 1_000, 1_000, "0.25", 1),
        )
        result = one_settlement(
            awards=awards,
            readings=(
                reading("buyer-a", peer_import_wh=1_000),
                reading("buyer-b", peer_import_wh=1_000),
                reading("seller", peer_export_wh=1_500),
            ),
        )

        self.assertEqual(result.status, SettlementStatus.HELD)
        self.assertEqual(result.lines, ())
        self.assertIn("ambiguous_meter_capacity", {issue.code for issue in result.issues})

    def test_invalid_meter_and_price_inputs_are_rejected(self) -> None:
        with self.assertRaises(SettlementInputError):
            one_settlement(
                readings=(
                    reading("buyer", peer_import_wh=-1),
                    reading("seller", peer_export_wh=1_000),
                )
            )
        with self.assertRaises(SettlementInputError):
            one_settlement(awards=(replace(one_award(), price_per_kwh="NaN"),))
        with self.assertRaises(SettlementInputError):
            one_settlement(awards=(replace(one_award(), price_per_kwh=0.25),))  # type: ignore[arg-type]

    def test_duplicate_meter_evidence_is_rejected(self) -> None:
        buyer_reading = reading("buyer", peer_import_wh=1_000)
        with self.assertRaises(SettlementInputError):
            one_settlement(
                readings=(buyer_reading, buyer_reading, reading("seller", peer_export_wh=1_000))
            )

    def test_duplicate_settlement_is_idempotent_and_changed_hash_conflicts(self) -> None:
        result = one_settlement()
        journal = append_settlement((), result, "request-1")
        retry = append_settlement(journal, result, "request-1")

        self.assertEqual(retry, journal)
        self.assertEqual(len(retry), 1)
        changed = replace(result, input_hash="different-input-hash")
        with self.assertRaises(IdempotencyConflict):
            append_settlement(journal, changed, "request-1")

    def test_reversal_is_append_only_and_idempotent(self) -> None:
        original_result = one_settlement()
        journal = append_settlement((), original_result, "request-1")
        original = journal[0]
        corrected = append_reversal(
            journal, transaction_id=original.transaction_id, idempotency_key="correction-1"
        )

        self.assertEqual(len(corrected), 2)
        self.assertIs(corrected[0], original)
        self.assertEqual(corrected[1].reverses_transaction_id, original.transaction_id)
        self.assertEqual(build_statement(corrected, "buyer").net_debit_minor, 0)
        self.assertEqual(
            append_reversal(
                corrected,
                transaction_id=original.transaction_id,
                idempotency_key="correction-1",
            ),
            corrected,
        )

    def test_delta_adjustment_is_linked_and_does_not_mutate_original(self) -> None:
        result = one_settlement(
            readings=(
                reading("buyer", peer_import_wh=1_000),
                reading("seller", peer_export_wh=1_000),
            )
        )
        journal = append_settlement((), result, "request-1")
        original = journal[0]
        adjustment = (
            JournalLine(
                line_id="buyer-peer-correction",
                kind="peer_energy_adjustment",
                account="buyer_peer_energy_charge",
                participant_id="buyer",
                debit_minor=0,
                credit_minor=5,
                energy_wh=-200,
                source_ids=("meter-correction-v2",),
            ),
            JournalLine(
                line_id="seller-peer-correction",
                kind="peer_energy_adjustment",
                account="seller_peer_proceeds_payable",
                participant_id="seller",
                debit_minor=5,
                credit_minor=0,
                energy_wh=-200,
                source_ids=("meter-correction-v2",),
            ),
        )
        corrected = append_adjustment(
            journal,
            transaction_id=original.transaction_id,
            idempotency_key="adjustment-1",
            lines=adjustment,
        )

        self.assertEqual(len(corrected), 2)
        self.assertIs(corrected[0], original)
        self.assertEqual(corrected[1].adjusts_transaction_id, original.transaction_id)
        self.assertEqual(build_statement(corrected, "buyer").net_debit_minor, 20)
        with self.assertRaises(JournalInvariantError):
            append_adjustment(
                journal,
                transaction_id=original.transaction_id,
                idempotency_key="unbalanced-adjustment",
                lines=adjustment[:1],
            )

    def test_half_even_minor_unit_ties(self) -> None:
        even_down = one_settlement(
            awards=(one_award(offered_wh=100, awarded_wh=100, price_per_kwh="0.05"),),
            readings=(
                reading("buyer", peer_import_wh=100),
                reading("seller", peer_export_wh=100),
            ),
        )
        odd_up = one_settlement(
            awards=(one_award(offered_wh=100, awarded_wh=100, price_per_kwh="0.15"),),
            readings=(
                reading("buyer", peer_import_wh=100),
                reading("seller", peer_export_wh=100),
            ),
        )

        self.assertEqual(even_down.peer_gross_minor, 0)
        self.assertEqual(odd_up.peer_gross_minor, 2)

    def test_residual_minor_unit_goes_to_stable_ids(self) -> None:
        awards = (
            Award("z-allocation", INTERVAL, "buyer-b", "seller-b", 1, 1, "5", 1),
            Award("a-allocation", INTERVAL, "buyer-a", "seller-a", 1, 1, "5", 1),
        )
        readings = (
            reading("buyer-a", peer_import_wh=1),
            reading("seller-a", peer_export_wh=1),
            reading("buyer-b", peer_import_wh=1),
            reading("seller-b", peer_export_wh=1),
        )
        result = one_settlement(awards=awards, readings=readings)
        buyer_debits = {
            line.participant_id: line.debit_minor
            for line in result.lines
            if line.kind == "peer_energy_charge"
        }
        seller_credits = {
            line.participant_id: line.credit_minor
            for line in result.lines
            if line.kind == "peer_energy_proceeds"
        }

        self.assertEqual(result.peer_gross_minor, 1)
        self.assertEqual(buyer_debits, {"buyer-a": 1})
        self.assertEqual(seller_credits, {"seller-a": 1})
        reversed_result = one_settlement(awards=tuple(reversed(awards)), readings=readings)
        self.assertEqual(reversed_result.lines, result.lines)


if __name__ == "__main__":
    unittest.main()
