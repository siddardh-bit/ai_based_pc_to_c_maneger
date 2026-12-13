# Simulated settlement

This package provides pure Python functions for reconciling simulated community awards with simulated meter evidence, calculating non-payable ledger lines, appending those lines to an immutable journal, and deriving participant statements.

It does not connect to payment providers or utilities, hold or transfer funds, create payout instructions, or issue grid commands. A simulated payable is an accounting record only.

## Contract

- Requires Python 3.11 or newer; uses only the standard library.
- Energy quantities are non-negative integer watt-hours (`Wh`); correction energy deltas may be signed.
- Prices are finite, non-negative decimal strings named `price_per_kwh` (and `utility_price_per_kwh` for fallback). Binary floats are rejected.
- The virtual currency is `SIM` with two minor digits. Amounts in journal lines and fee assessments are integer minor units.
- Awards and utility tariffs carry explicit revisions/versions so the input hash and journal preserve the applied configuration.
- Peer allocations in one interval must have a single uniform peer price. Utility fallback uses its own price and remains a separate journal line.
- Fee payer and fee basis remain policy inputs. Callers pass explicit `FeeAssessment` records; the package does not infer a fee or select its payer.
- Meter readings provide source-attributed peer import, peer export, and utility import. Missing, non-final, or disputed readings hold the interval. Invalid values raise `SettlementInputError`.
- Unmatched awards and meter quantities are returned as unpriced variances. They are never silently billed.

The current deterministic money policy is `half-even-v1`: Decimal rate arithmetic rounds to integer minor units with `ROUND_HALF_EVEN`. Where integer minor units must be divided among participants, the largest-remainder method assigns any residual by descending remainder and then ascending stable participant ID.

## Example

```python
from simulated_settlement import Award, MeterReading, calculate_settlement

result = calculate_settlement(
    settlement_id="settlement-2026-01-01T00:00Z",
    settlement_revision=1,
    interval_id="interval-2026-01-01T00:00Z",
    awards=(
        Award(
            allocation_id="allocation-1",
            interval_id="interval-2026-01-01T00:00Z",
            buyer_id="home-buyer",
            seller_id="home-seller",
            offered_wh=1_200,
            awarded_wh=1_000,
            price_per_kwh="0.25",
            award_revision=1,
        ),
    ),
    meter_readings=(
        MeterReading(
            reading_id="reading-buyer-v1",
            interval_id="interval-2026-01-01T00:00Z",
            participant_id="home-buyer",
            revision=1,
            peer_import_wh=1_000,
            peer_export_wh=0,
            utility_import_wh=200,
        ),
        MeterReading(
            reading_id="reading-seller-v1",
            interval_id="interval-2026-01-01T00:00Z",
            participant_id="home-seller",
            revision=1,
            peer_import_wh=0,
            peer_export_wh=1_000,
            utility_import_wh=0,
        ),
    ),
    utility_price_per_kwh="0.10",
    utility_tariff_version="utility-tariff-v1",
)

assert result.status.value == "ready"
```

`calculate_settlement` is pure and returns candidate journal lines; it does not persist or post them. Use `append_settlement` with a caller-provided idempotency key to produce a new immutable journal tuple. Repeating the same key and input is a no-op; reusing the key with different inputs raises `IdempotencyConflict`. `append_reversal` and `append_adjustment` create new linked transactions without changing prior entries. `build_statement` derives a participant view from the journal.

## Run focused tests

From the repository root, using a Python 3.11+ interpreter (Windows launcher example):

```powershell
py -3 -m unittest discover -s simulated_settlement/tests -v
```

The tests cover exact peer/utility/fee lines, peer/grid price separation, partial metered delivery, missing and disputed evidence, validation failures, idempotent retries, corrections, half-even ties, and stable residual allocation.
