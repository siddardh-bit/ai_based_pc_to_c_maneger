# Simulated energy settlement

**Status:** Architecture specification with a runnable pure-Python module; remaining product policies are listed below.

## 1. Purpose and scope

This document describes a simulation-only accounting model for a residential prosumer energy marketplace. Energy is allocated through a simulated grid model; money exists only as ledger entries and participant statements. This is not a real market design, tariff or tax opinion, certified meter specification, or accounting standard.

The settlement component must not connect to payment providers, hold or transfer funds, issue grid commands, or imply that a simulated payable has been paid. External payment rails, escrow, real utility settlement, and regulatory assumptions are explicitly out of scope.

### Confirmed v0 context

- Delivery is modeled in 15-minute intervals (96 intervals per day).
- There are no batteries. Essential demand is protected, and flexible demand is curtailed first.
- Community offers can be partially accepted.
- Accepted community energy has one uniform peer clearing price per interval.
- Utility fallback has a separate configurable tariff and must not set or change the peer clearing price.
- Metered simulated delivery, rather than the award alone, informs settlement.
- The platform fee is separate from energy prices.
- The module contract uses integer Wh, decimal-string `price_per_kwh`, and virtual currency `SIM` with two minor digits.
- The module's money rounding is versioned as `half-even-v1`; residual minor units are allocated deterministically by stable IDs.

These are the confirmed simulation inputs for this design. The package is intentionally limited to the specified virtual currency and arithmetic contract; it does not decide how the broader product should handle losses, late readings, mismatches, or fee liability.

### Architecture recommendations

- Keep market clearing, dispatch/metering, tariff configuration, and settlement as separate inputs or services.
- Make settlement calculation deterministic for a fixed set of versioned inputs.
- Persist an append-only, balanced journal; derive participant statements and displayed balances from it.
- Hold incomplete or inconsistent intervals rather than inventing quantities or silently posting estimated charges.

Recommendations are not product policy until accepted by the owning workstreams.

## 2. Domain records and proposed data contracts

The `simulated_settlement/` Python package implements the pure calculation and append-only journal helpers described here. These names are package input/output concepts, not HTTP endpoints or an integrated backend persistence schema. IDs should be stable, and source records should be immutable or revisioned.

### Market interval

An interval has a stable `marketId` and `intervalId`, start and end timestamps, and a consistent timezone convention. UTC interval boundaries are recommended so that intervals remain stable across daylight-saving changes. The interval duration is 15 minutes in v0.

### Quote and award

A quote is indicative only. It must not create a payable, receivable, ledger entry, reservation of money, or promise of delivery.

A final award snapshot should include:

| Field | Meaning |
|---|---|
| `allocation_id`, `award_revision` | Stable allocation identity and clearing revision |
| `interval_id` | Delivery interval |
| `buyer_id`, `seller_id` | Simulation participant identifiers |
| `offered_wh`, `awarded_wh` | Offered and accepted quantities as integer Wh; partial acceptance is explicit |
| `price_per_kwh` | Non-negative decimal string; identical across peer allocations in the interval |
| `algorithm_version`, `input_snapshot_id` | Reproduction and audit references supplied by the backend |

Each award must satisfy `0 <= awardedWh <= offeredWh`. Final delivery may be lower than the award after metered reconciliation.

The award records the price produced by the peer clearing process. Utility fallback volume and tariff are separate dispatch/configuration inputs and are not an auction input that can determine the peer price.

### Meter observation

A `MeterReading` identifies a participant, interval, reading ID and revision, source-attributed `peer_import_wh`, `peer_export_wh`, `utility_import_wh`, and `final`/`disputed` flags. All quantities are integer Wh. Missing, non-final, or disputed readings for award participants hold the interval; malformed values are rejected with a typed validation error.

To settle peer and utility energy separately, the settlement boundary needs source attribution. It should receive peer-attributed buyer import and seller export, utility-fallback import, and total import/export (or equivalent dispatch allocations from which these values can be deterministically derived). Aggregate import/export without provenance cannot establish which source supplied a buyer or which export served a peer allocation.

The exact attribution contract, source of truth, and handling of estimated readings remain open. No meter is assumed to be certified or connected to an actual grid.

### Settlement run and journal

A settlement result is the deterministic result for an interval and a fixed set of award, meter, tariff, fee-policy, and calculation revisions. It contains:

- a unique settlement ID and revision;
- the source IDs and revisions consumed;
- matched peer Wh, utility fallback Wh, and any signed variance Wh;
- the applied peer and utility rates, fee policy reference, currency metadata, and calculated minor-unit amounts;
- the input hash, calculation version, creation time, and initiating process or actor;
- state transitions, holds, dispute references, and correction lineage.

The package's `calculate_settlement` returns a `ready` or `held` result plus candidate lines. Invalid contracts raise `SettlementInputError`. `append_settlement` refuses held results and appends a balanced journal transaction to a new tuple; it does not persist to a database. Each immutable line identifies the settlement, participant or platform account, account purpose, debit or credit amount in integer minor units, currency, related energy quantity, and source IDs. The transaction retains the input hash, source revisions, rates, tariff version, currency, and rounding version. This is a simulation ledger invariant, not a claim of compliance with an accounting standard.

The pure module does not invent posting timestamps or actors; a future persistence layer must record those alongside the append-only transaction.

## 3. Lifecycle and state machine

The state is a projection over append-only events. State changes must retain their history.

| State | Meaning | Allowed next state |
|---|---|---|
| `quoted` | Indicative estimate only; no financial posting | `awarded`, `expired`, `cancelled` |
| `awarded` | Final clearing snapshot recorded; delivery not yet settled | `meter_pending` |
| `meter_pending` | Waiting for required interval observations or finalization | `reconciling`, `held` |
| `held` | Inputs are missing, invalid, stale, or inconsistent; no posting | `meter_pending`, `reconciling`, `cancelled` |
| `reconciling` | Deterministic matching and amount calculation in progress | `reconciled`, `held` |
| `reconciled` | Quantities and amounts are calculated but not yet posted | `posted`, `held` |
| `posted` | Balanced simulated journal entries are committed | `disputed`, `adjusted` |
| `disputed` | A dispute is recorded against a posted result | `posted` (no change), `adjusted` |
| `adjusted` | A linked reversal or adjustment has been posted | `disputed`, `adjusted` |

`expired` and `cancelled` are terminal for unposted quotes or awards under a selected cancellation policy. They do not erase events or journal entries. A posted settlement is never returned to a pre-posting state; a correction creates a new revision and journal activity.

The state machine above is the lifecycle model, not an implemented service workflow. The Python package currently implements deterministic calculation (`ready`/`held`), append-to-new-tuple journal operations, and statement projection; persistence, scheduling, dispute-case management, and API state transitions remain backend work.

Recommended processing sequence:

1. **Quote:** Calculate an estimate from current offers and tariffs. Mark it indicative, version its inputs, and create no ledger records.
2. **Clear and award:** The market allocator records accepted allocations, including partial offers, and the interval's uniform peer price. Freeze the award inputs and revision.
3. **Await readings:** Collect simulated meter/dispatch observations for the same interval. Incomplete readings remain pending; invalid or conflicting inputs are held with a reason.
4. **Reconcile:** Match actual eligible delivered quantities against the award and meter constraints. Calculate peer, utility, and fee lines independently. Emit variances and detailed calculation provenance.
5. **Post atomically:** In one database transaction, create the settlement posting and all balanced journal lines, enforce uniqueness, and advance the projection to `posted`. If any line cannot be posted, none of the journal transaction is committed.
6. **Dispute or correct:** Record the dispute and evidence. Resolve it without changing historical rows. If money amounts or quantities change, post a linked reversal or delta adjustment under a new settlement revision.

Whether a dispute suspends a simulated payable, when meter data is final, and whether an interval may be cancelled after an award are unresolved policies.

## 4. Metered reconciliation and conservation

For each allocation `i`, let `awardWh_i` be its accepted peer quantity, `sellerAvailableWh_i` its eligible metered export capacity, and `buyerAvailableWh_i` its eligible import capacity. The matched quantity `matchedWh_i` must satisfy:

```text
0 <= awardedWh_i <= offeredWh_i
0 <= matchedWh_i <= awardedWh_i
sum of allocations using a seller <= that seller's eligible peer export Wh
sum of allocations using a buyer <= that buyer's eligible peer import Wh
```

If meter observations are totals by participant rather than allocation, the reconciler must consume each participant's capacity only once across all allocations. A deterministic matching/priority method is required; the choice of priority or proportional allocation is open. The algorithm version and ordering inputs must be retained for replay.

The package allows a single allocation to reconcile partially. If a participant-level import/export reading is below the combined award quantities of multiple allocations, it returns `held` rather than choosing an allocation to favor. Allocation-specific delivery evidence or a separately approved allocation policy is needed to resolve that ambiguity.

Under an explicitly selected **no-loss** assumption:

```text
sum(matched peer delivery to buyers) = sum(matched peer export from sellers)
```

If losses are modeled, the model must instead account for them explicitly, for example as seller-side exported Wh equaling buyer-side delivered Wh plus modeled loss Wh. The loss calculation, who bears it, and its financial treatment are not decided here. Do not silently hide a conservation gap as a fee or change the peer price to absorb it.

Utility fallback is reconciled from its own attributed delivered Wh. It is not inferred by charging every buyer import at both the peer rate and utility tariff. If input attribution cannot distinguish peer and utility energy, hold the interval rather than double-bill or guess.

Any excess generation, unmet award, buyer shortfall, unmatched offer, or meter mismatch is retained as a visible variance with source quantities and reason. Whether a variance triggers a later utility fallback charge, remains unpriced, or follows another policy is unresolved.

## 5. Units, rates, and rounding

### Exact units

- Store offer, award, import, export, delivery, fallback, and loss quantities as integer watt-hours (`Wh`). Store variance as signed integer Wh, or as a non-negative magnitude plus an explicit direction.
- Convert units only at a defined calculation boundary: `1 kWh = 1,000 Wh`. Do not store energy quantities in binary floating point.
- Store posted money as integer minor units. This module supports only virtual currency `SIM` with minor-unit exponent 2 (`100` minor units per `SIM`); it does not support FX or real-money amounts.
- Prices use the backend contract field `price_per_kwh` as finite, non-negative decimal strings. The utility tariff uses a separate decimal-string `utility_price_per_kwh`.

### Rate representation

The module parses rate strings as `Decimal` and never accepts binary floats. Before rounding, the amount in `SIM` minor units is:

```text
unrounded_minor = Decimal(price_per_kwh) * Decimal(delivered_wh) * 100 / 1,000
rounded_minor   = round_half_even(unrounded_minor)
```

The utility tariff uses the same conversion independently on utility fallback Wh. Invalid or excessively long price strings and invalid quantities fail explicitly.

### Implemented deterministic rounding and residual allocation

The module uses the version constant `half-even-v1`. It computes the interval gross once, rounds it to integer minor units using Decimal `ROUND_HALF_EVEN`, and apportions that gross separately over buyer and seller participant Wh:

1. Sum matched peer Wh for the interval, `Q = sum(matched_wh_i)`.
2. Compute one gross amount from the uniform `price_per_kwh` and `Q`, rounded to minor units under `half-even-v1`.
3. For each participant, compute the exact integer quotient and remainder of `gross_minor * participant_matched_wh / Q`.
4. Give each participant the quotient, then distribute leftover minor units by descending remainder and ascending stable participant ID.
5. Apply the same apportionment independently on buyer and seller sides and assert both sides total exactly the interval gross.

This keeps peer debits equal to gross seller credits despite fractional minor-unit shares. Utility fallback uses the same deterministic apportionment over utility imports, but its own tariff. Fee amounts are passed in as explicit integer-minor-unit assessments because the fee basis and payer remain policy decisions; the module never folds fees into energy prices. Any future rounding change requires a new policy version.

## 6. Journal and statement examples

The journal is double-entry-style: simulated account debits and credits balance, but do not represent cash movement or prescribe a legal chart of accounts.

Illustrative amounts below use `SIM` minor units. They are examples of separate journal legs, not selected tariffs or fee amounts:

| Event | Debit | Credit |
|---|---|---|
| Peer energy gross is 2,400 SIM minor | Buyer peer-energy charge: 2,400 | Seller peer-energy proceeds payable: 2,400 |
| Separately calculated fee is 60 SIM minor, if the selected policy charges the buyer | Buyer platform-fee charge: 60 | Platform fee revenue: 60 |
| Utility fallback is 900 SIM minor at its separate tariff | Buyer utility-energy charge: 900 | Simulated utility-provider payable: 900 |

The buyer statement would show three distinct lines: peer energy, platform fee, and utility fallback. The seller statement would show gross peer proceeds payable. The platform statement would show the fee line. The utility-provider account would show the utility payable. Fee payer and amount are illustrative and remain undecided.

Seller proceeds and utility-provider amounts are simulated obligations only. A payout status, if later shown, must not imply a transfer. The ledger contains no payment instruction, bank account, payment token, or provider transaction.

## 7. Idempotency, correction, and disputes

### Idempotency

The caller supplies an idempotency key for posting. The package stores it with a canonical input hash that includes:

```text
settlementId + intervalId + settlementRevision + awardRevision
+ meterReadingIds/revisions + utilityTariffVersion + feePolicyVersions
+ currencyCode + roundingPolicyVersion + calculationInputs
```

`append_settlement` operates on an immutable journal tuple: a retry with the same key and hash returns the existing tuple and cannot duplicate journal lines; the same key with a different hash raises `IdempotencyConflict`. A separate persistent backend must enforce the same rule with a unique database constraint and atomically write the settlement header and all journal lines. Source award and meter ingestion should also use stable event IDs so at-least-once delivery does not create duplicates.

A new meter reading, policy version, or corrected source is not a retry of the old settlement: it requires a new settlement revision with explicit lineage. A changed tariff or fee configuration does not silently reprice an already posted interval.

### Append-only corrections

Preserve the original settlement and journal lines. A correction can use either:

- **Reversal and repost:** append exact inverse lines referencing the original, then post the corrected settlement under a new revision; or
- **Delta adjustment:** append only the balanced difference, linked to the original and the corrected input.

For example, if a posted buyer peer charge and seller payable credit were each 2,400 minor units but corrected metering makes the gross 2,340, an append-only delta could debit seller payable by 60 and credit the buyer peer charge by 60. The two adjustment lines balance; the original 2,400 lines remain untouched. This is illustrative, not a decision between correction methods.

A simulated buyer credit is an accounting adjustment, not a payment refund. Provider payable changes are also ledger-only.

### Dispute record

A dispute record should include a stable case ID, settlement ID/revision, participant IDs, reason code, status, timestamps, evidence references, assigned resolver or process, and resolution/correction link. Disputes append events; they do not erase or mutate a posted result. Whether a disputed payable is hidden, held, or left visible on statements is an open display/accounting policy.

## 8. Failure behavior and audit/privacy

| Condition | Recommended behavior |
|---|---|
| Missing, late, or non-final meter data | Keep `meter_pending` or move to `held`; create no financial lines |
| Invalid units, negative input Wh, unsupported currency, or arithmetic overflow | Reject or hold reconciliation with a specific reason; never coerce or silently round inputs |
| Seller/buyer capacities, source attribution, or conservation do not reconcile | Hold and emit a quantified variance; apply no guessed source or price |
| Stale/missing tariff or fee-policy version | Hold; do not substitute the current configuration retroactively |
| Duplicate posting with identical idempotency key and input hash | Return the existing settlement result |
| Same idempotency key with changed inputs | Return a conflict; require a new revision |
| Failure during journal write | Roll back the complete transaction; no partial debit, credit, or advanced `posted` state |
| Dispute opened after posting | Append the dispute event; preserve history and use a later adjustment if needed |

These failure actions are architecture recommendations. Product policy must still define timeouts, retry limits, operator resolution, and whether held intervals can be cancelled.

Keep only the participant and meter references needed to explain and reproduce the simulated result. Prefer opaque participant IDs and references to controlled source records over duplicating raw household usage data in journal descriptions. Apply access controls to meter detail and dispute evidence, define retention with the owning product/security workstreams, and avoid logging unnecessary personal data. This document does not establish a legal retention or privacy policy.

For auditability, retain source IDs/revisions, input hash, market interval, applied peer price, tariff and fee versions, calculation version, rounding-policy version, actor/process, timestamps, journal lineage, and dispute references. A calculation should be reproducible from these versioned inputs. The pure package produces source references and hashes; its caller supplies actor and persistence timestamps.

## 9. Service boundaries

| Boundary | Supplies or owns | Settlement responsibility |
|---|---|---|
| Market allocation | Final peer award snapshot and uniform interval price | Consume immutable award and revision; do not recalculate clearing |
| Simulated dispatch/metering | Revisioned participant readings and peer/utility source attribution | Validate interval, quality, and eligible quantity constraints |
| Tariff configuration | Utility tariff effective for the interval and version | Calculate the utility line independently of peer clearing |
| Fee configuration | Fee policy and version | Calculate the separate fee line; payer/basis remain policy inputs |
| Settlement calculator | Deterministic calculation over frozen inputs | Produce matched quantities, amounts, variances, and audit provenance |
| Simulated ledger/statements | Append-only journal and derived balances | Enforce balancing, idempotency, and correction lineage; never transfer funds |

The repository does not yet have integrated backend persistence/API interfaces for this package. These boundaries are proposed contracts, not descriptions of an existing service.

## 10. Behavioral acceptance criteria

The design is ready for implementation review when tests can demonstrate that:

1. A quote and an award alone create no financial ledger entries.
2. Partial community awards remain bounded by offered/awarded quantities, and all accepted peer allocations use the single interval clearing price.
3. Utility fallback is calculated from its own attributed Wh and tariff version and cannot change peer price or peer energy amounts.
4. Fee entries are separate from peer and utility energy entries, and the fee payer/basis is provided by an explicit versioned policy.
5. Meter reconciliation cannot allocate more peer energy than award or eligible buyer/seller meter quantities; the configured loss model conserves energy or emits explicit loss.
6. All stored energy quantities use integer Wh, all posted amounts use integer minor units in `SIM`, and rate calculations avoid binary floating point.
7. The selected rounding and residual algorithm is deterministic; aggregate peer buyer debits equal aggregate seller gross credits exactly.
8. Each journal transaction balances by currency, and a failure cannot leave a partial posting.
9. Repeating an identical settlement request cannot duplicate entries; changed input under an old key conflicts and requires a new revision.
10. Corrections, credits, and dispute resolutions append linked records and never mutate posted history or imply a real refund.
11. Missing, stale, invalid, or inconsistent inputs produce explicit held/rejected outcomes or visible unpriced variances rather than silent defaults or bills.
12. Audit references are sufficient to reproduce a settlement while minimizing unnecessary personal meter data.

## 11. Open policy questions

These must remain explicit until the product and relevant workstreams decide them:

- Whether a future product release needs any currency beyond the module's virtual `SIM` with two minor digits; no FX or real-money conversion is supported.
- Whether the adopted module calculation policy (`half-even-v1` plus largest remainder with stable-ID tie-breaks) should change; any change requires a new version and migration/replay decision.
- Platform-fee payer or payers, calculation basis, timing, and any tax treatment.
- Meter finalization rules, late/missing readings, provisional data, and dispute window.
- Whether grid losses are modeled, how they are measured, and who bears their energy and financial effect.
- Matching order when participant-level readings cover multiple awards.
- Treatment of shortfalls, excess generation, unmatched awards, and meter mismatches; when utility fallback covers unmet demand; and whether variances remain unpriced.
- Whether a posted dispute suspends a displayed simulated payable.
- Whether to display simulated payout status, without implying that money was transferred.
- Reversal-and-repost versus delta adjustment as the correction convention.
- Retention and access policy for meter evidence and dispute records.

The executable implementation and its invocation instructions are in [the simulated-settlement module](../../simulated_settlement/README.md). The repository still has no integrated backend persistence/API implementation; this package is a pure in-memory component.
