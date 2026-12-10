# Simulated energy settlement

**Status:** Proposed architecture; policy choices listed below are not finalized.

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

These are the confirmed simulation inputs for this design. They do not decide how to handle losses, late readings, mismatches, fee liability, or currency precision.

### Architecture recommendations

- Keep market clearing, dispatch/metering, tariff configuration, and settlement as separate inputs or services.
- Make settlement calculation deterministic for a fixed set of versioned inputs.
- Persist an append-only, balanced journal; derive participant statements and displayed balances from it.
- Hold incomplete or inconsistent intervals rather than inventing quantities or silently posting estimated charges.

Recommendations are not product policy until accepted by the owning workstreams.

## 2. Domain records and proposed data contracts

Names below describe concepts, not existing repository types or committed API schemas. IDs should be stable, and source records should be immutable or revisioned.

### Market interval

An interval has a stable `marketId` and `intervalId`, start and end timestamps, and a consistent timezone convention. UTC interval boundaries are recommended so that intervals remain stable across daylight-saving changes. The interval duration is 15 minutes in v0.

### Quote and award

A quote is indicative only. It must not create a payable, receivable, ledger entry, reservation of money, or promise of delivery.

A final award snapshot should include:

| Field | Meaning |
|---|---|
| `awardId`, `awardRevision` | Stable identity and revision for clearing output |
| `marketId`, `intervalId` | Market and delivery interval |
| `allocationId` | Stable buyer-seller allocation identifier |
| `buyerId`, `sellerId` | Simulation participant identifiers |
| `offeredWh`, `awardedWh` | Offered and accepted quantities; partial acceptance is explicit |
| `peerRate` | Exact fixed-scale or rational peer clearing rate for the interval |
| `currencyCode`, `minorUnitExponent` | Currency representation used for simulated amounts |
| `algorithmVersion`, `inputSnapshotId` | Reproduction and audit references |

Each award must satisfy `0 <= awardedWh <= offeredWh`. Final delivery may be lower than the award after metered reconciliation.

The award records the price produced by the peer clearing process. Utility fallback volume and tariff are separate dispatch/configuration inputs and are not an auction input that can determine the peer price.

### Meter observation

A simulated meter observation should identify the participant, interval, observation ID and revision, measurement source, quality/validation status, and whether the reading is final under the selected finalization policy. Energy measurements use integer Wh.

To settle peer and utility energy separately, the settlement boundary needs source attribution. It should receive peer-attributed buyer import and seller export, utility-fallback import, and total import/export (or equivalent dispatch allocations from which these values can be deterministically derived). Aggregate import/export without provenance cannot establish which source supplied a buyer or which export served a peer allocation.

The exact attribution contract, source of truth, and handling of estimated readings remain open. No meter is assumed to be certified or connected to an actual grid.

### Settlement run and journal

A settlement run is the deterministic result for an interval and a fixed set of award, meter, tariff, fee-policy, and calculation revisions. It contains:

- a unique settlement ID and revision;
- the source IDs and revisions consumed;
- matched peer Wh, utility fallback Wh, and any signed variance Wh;
- the applied peer and utility rates, fee policy reference, currency metadata, and calculated minor-unit amounts;
- the input hash, calculation version, creation time, and initiating process or actor;
- state transitions, holds, dispute references, and correction lineage.

A posted journal transaction contains immutable lines. Each line identifies the settlement, participant or platform account, account purpose, debit or credit amount in integer minor units, currency, relevant energy quantity, and source references. Financial debits and credits must balance per currency within each transaction. This is a simulation ledger invariant, not a claim of compliance with a particular accounting standard.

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
- Store posted money as an integer number of currency minor units, accompanied by a currency code and explicit minor-unit exponent. Do not assume every currency has two decimal places.
- Do not net or compare amounts from different currencies. Multi-currency support and any exchange-rate policy are out of scope until explicitly chosen.

### Rate representation

Represent a price or tariff as an exact rational value or a fixed-precision integer with a declared scale. For example, define `rateAtomsPerKWh` as minor units per kWh multiplied by `rateScale`; for `deliveredWh`, the unrounded amount is:

```text
numerator   = rateAtomsPerKWh * deliveredWh
denominator = 1,000 * rateScale
unrounded minor units = numerator / denominator
```

Use checked integer arithmetic with sufficient width for the largest supported values. Overflow, an unsupported scale, a missing currency, or incompatible currency metadata must fail reconciliation rather than wrap or truncate.

### Candidate deterministic allocation algorithm (not an adopted rounding policy)

The following is a candidate for balancing peer amounts; the rounding mode and residual rules remain open:

1. Sum matched peer Wh for the interval, `Q = sum(matchedWh_i)`.
2. Compute one interval gross amount from the uniform peer rate and `Q`, rounding the exact rational result once to integer minor units using a selected, versioned rounding mode.
3. On the buyer side and independently on the seller side, calculate each participant's exact share as `grossMinor * participantMatchedWh / Q`.
4. Take each share's floor, then distribute the remaining minor units to the largest fractional remainders. Break equal remainders with a stable allocation or participant ID.
5. Assert that buyer peer debits sum to the interval gross and seller gross credits also sum to that same interval gross.

This makes aggregate buyer and seller peer-energy legs equal even when individual shares have fractional minor units. It is a proposal, not a decision: the rounding mode, whether to round per interval or per allocation, residual tie-break key, treatment of negative adjustments, and fee/tariff rounding all require approval and versioning. Whatever policy is selected must be deterministic and replayable.

Utility fallback is calculated from utility Wh and its own tariff/version using the selected arithmetic policy. Platform fees are calculated as separate amounts using a versioned fee policy. Neither is included in the peer clearing price or peer gross.

## 6. Journal and statement examples

The journal is double-entry-style: simulated account debits and credits balance, but do not represent cash movement or prescribe a legal chart of accounts.

Illustrative amounts below use generic `CU` minor units only; they are not a selected currency, tariff, fee, or pricing example:

| Event | Debit | Credit |
|---|---|---|
| Peer energy gross is 2,400 CU minor | Buyer peer-energy charge: 2,400 | Seller peer-energy proceeds payable: 2,400 |
| Separately calculated fee is 60 CU minor, if the selected policy charges the buyer | Buyer platform-fee charge: 60 | Platform fee revenue: 60 |
| Utility fallback is 900 CU minor at its separate tariff | Buyer utility-energy charge: 900 | Simulated utility-provider payable: 900 |

The buyer statement would show three distinct lines: peer energy, platform fee, and utility fallback. The seller statement would show gross peer proceeds payable. The platform statement would show the fee line. The utility-provider account would show the utility payable. Fee payer and amount are illustrative and remain undecided.

Seller proceeds and utility-provider amounts are simulated obligations only. A payout status, if later shown, must not imply a transfer. The ledger contains no payment instruction, bank account, payment token, or provider transaction.

## 7. Idempotency, correction, and disputes

### Idempotency

Use a unique settlement key derived from:

```text
marketId + intervalId + awardRevision + meterRevisionSet
+ tariffVersion + feePolicyVersion + calculationVersion + settlementRevision
```

Persist the normalized-input hash with the key. A retry with the same key and same hash returns the existing result and cannot duplicate journal lines. A request using the same key with a different hash is a conflict and must not overwrite the posted result. Create the settlement header and all journal lines atomically under a uniqueness constraint. Source award and meter ingestion also use stable event IDs so at-least-once delivery does not create duplicates.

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
| Invalid units, negative non-variance Wh, unknown currency/scale, or arithmetic overflow | Reject or hold reconciliation with a specific reason; never coerce or silently round inputs |
| Seller/buyer capacities, source attribution, or conservation do not reconcile | Hold and emit a quantified variance; apply no guessed source or price |
| Stale/missing tariff or fee-policy version | Hold; do not substitute the current configuration retroactively |
| Duplicate posting with identical idempotency key and input hash | Return the existing settlement result |
| Same idempotency key with changed inputs | Return a conflict; require a new revision |
| Failure during journal write | Roll back the complete transaction; no partial debit, credit, or advanced `posted` state |
| Dispute opened after posting | Append the dispute event; preserve history and use a later adjustment if needed |

These failure actions are architecture recommendations. Product policy must still define timeouts, retry limits, operator resolution, and whether held intervals can be cancelled.

Keep only the participant and meter references needed to explain and reproduce the simulated result. Prefer opaque participant IDs and references to controlled source records over duplicating raw household usage data in journal descriptions. Apply access controls to meter detail and dispute evidence, define retention with the owning product/security workstreams, and avoid logging unnecessary personal data. This document does not establish a legal retention or privacy policy.

For auditability, retain source IDs/revisions, input hash, market interval, applied peer price, tariff and fee versions, calculation version, rounding-policy version once selected, actor/process, timestamps, journal lineage, and dispute references. A calculation should be reproducible from these versioned inputs.

## 9. Service boundaries

| Boundary | Supplies or owns | Settlement responsibility |
|---|---|---|
| Market allocation | Final peer award snapshot and uniform interval price | Consume immutable award and revision; do not recalculate clearing |
| Simulated dispatch/metering | Revisioned participant readings and peer/utility source attribution | Validate interval, quality, and eligible quantity constraints |
| Tariff configuration | Utility tariff effective for the interval and version | Calculate the utility line independently of peer clearing |
| Fee configuration | Fee policy and version | Calculate the separate fee line; payer/basis remain policy inputs |
| Settlement calculator | Deterministic calculation over frozen inputs | Produce matched quantities, amounts, variances, and audit provenance |
| Simulated ledger/statements | Append-only journal and derived balances | Enforce balancing, idempotency, and correction lineage; never transfer funds |

No corresponding backend interfaces or settlement implementation were found in the repository when this document was prepared. These are proposed contracts, not descriptions of existing code.

## 10. Acceptance criteria

The design is ready for implementation review when tests can demonstrate that:

1. A quote and an award alone create no financial ledger entries.
2. Partial community awards remain bounded by offered/awarded quantities, and all accepted peer allocations use the single interval clearing price.
3. Utility fallback is calculated from its own attributed Wh and tariff version and cannot change peer price or peer energy amounts.
4. Fee entries are separate from peer and utility energy entries, and the fee payer/basis is provided by an explicit versioned policy.
5. Meter reconciliation cannot allocate more peer energy than award or eligible buyer/seller meter quantities; the configured loss model conserves energy or emits explicit loss.
6. All stored energy quantities use integer Wh, all posted amounts use integer minor units with currency metadata, and rate calculations avoid binary floating point.
7. The selected rounding and residual algorithm is deterministic; aggregate peer buyer debits equal aggregate seller gross credits exactly.
8. Each journal transaction balances by currency, and a failure cannot leave a partial posting.
9. Repeating an identical settlement request cannot duplicate entries; changed input under an old key conflicts and requires a new revision.
10. Corrections, credits, and dispute resolutions append linked records and never mutate posted history or imply a real refund.
11. Missing, stale, invalid, or inconsistent inputs produce explicit held/rejected outcomes rather than silent defaults.
12. Audit references are sufficient to reproduce a settlement while minimizing unnecessary personal meter data.

## 11. Open policy questions

These must remain explicit until the product and relevant workstreams decide them:

- Currency/currencies, minor-unit exponent, supported range, and maximum rate precision.
- Rounding mode, point of rounding, fee/tariff rounding, and residual tie-break policy.
- Platform-fee payer or payers, calculation basis, timing, and any tax treatment.
- Meter finalization rules, late/missing readings, provisional data, and dispute window.
- Whether grid losses are modeled, how they are measured, and who bears their energy and financial effect.
- Matching order when participant-level readings cover multiple awards.
- Treatment of shortfalls, excess generation, unmatched awards, and meter mismatches; when utility fallback covers unmet demand; and whether variances remain unpriced.
- Whether a posted dispute suspends a displayed simulated payable.
- Whether to display simulated payout status, without implying that money was transferred.
- Reversal-and-repost versus delta adjustment as the correction convention.
- Retention and access policy for meter evidence and dispute records.
