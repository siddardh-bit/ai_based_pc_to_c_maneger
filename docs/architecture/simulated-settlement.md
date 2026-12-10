# Simulated energy settlement

**Status:** Proposed design; product and accounting policies remain unresolved.

## Scope and simulation assumptions

This design describes accounting records for a jurisdiction-neutral residential prosumer simulation. Energy is allocated through the simulated grid model; money is represented only as ledger entries and participant statements. It does not initiate payments, hold funds, control grid equipment, or establish a real-world market, tariff, tax, or regulatory model.

The v0 simulation uses 15-minute delivery intervals (96 per day), has no batteries, protects essential demand, and curtails flexible demand first. Community offers may be partially accepted. Accepted community energy clears at one uniform peer price per interval. Utility fallback uses its own configurable tariff and must not determine or modify the peer clearing price. Metered simulated delivery, rather than an award alone, is the basis for settlement. The platform fee is a separate line item.

## Records and lifecycle

1. **Quote:** An indicative view of available community energy and estimated cost. A quote is not a commitment, receivable, payable, or ledger posting.
2. **Award:** The market allocator records immutable accepted quantities by interval and participant or buyer-seller allocation, along with the uniform peer clearing price and the versions of the allocation inputs and algorithm. Partial acceptance is represented explicitly. The award is not proof of delivery and does not post money.
3. **Meter observation:** The simulation records interval readings with stable observation IDs and revisions. The settlement boundary needs enough provenance to distinguish peer-delivered energy, utility fallback, eligible buyer imports, and seller exports; aggregate import/export alone cannot reliably attribute energy to either source.
4. **Reconciliation:** Once the required meter observations are final, a deterministic settlement calculation matches eligible measured delivery against awards and checks quantity conservation. It produces a per-interval settlement result and explicit variance records. Missing or invalid observations hold settlement rather than silently becoming estimated charges.
5. **Ledger posting:** The reconciled result is posted atomically as immutable, balanced simulated journal entries. Participant statements are derived from those entries; a quote, award, or reconciliation preview is not itself a posted balance.
6. **Dispute or correction:** A dispute records its status, reason, evidence references, and resolution. A corrected result is posted as a linked reversal or adjustment with a new revision. Previously posted entries and their audit history are never edited or deleted.

An interval settlement should retain references to its award, meter observations and revisions, tariff and fee policy versions, calculation version, input hash, timestamps, and initiating actor or process. This makes the result reproducible without treating the simulation as a certified meter or a real invoice.

## Reconciliation and ledger entries

For each interval, peer-settled energy must not exceed the awarded quantity or the eligible metered export and import available to the matching allocation. In a no-loss model, total peer buyer delivery and seller delivery must reconcile. Whether the simulation assumes zero losses is still an open policy choice. If attribution or quantities do not reconcile, retain the difference as a visible variance; do not silently bill it at the peer price or the utility tariff.

Keep the financial legs separate:

| Component | Simulated participant entry | Counter-entry |
|---|---|---|
| Peer energy | Buyer peer-energy charge | Seller peer-energy proceeds payable |
| Platform fee | Fee charge to the configured payer or payers | Platform fee revenue |
| Utility fallback | Buyer utility-energy charge | Simulated utility-provider payable |

The peer charge and seller gross proceeds use the same interval clearing price and matched peer quantity. The fee is never folded into that price. Utility fallback is calculated from its own metered quantity and the tariff effective for that interval; it is not included in peer-price formation. Provider proceeds and utility amounts are simulated payables, not payout instructions or evidence that money moved. Each journal transaction must balance within its currency.

## Units and arithmetic

- Represent energy quantities—offers, awards, imports, exports, and delivery—as non-negative integer watt-hours (`Wh`); represent variance as signed integer `Wh` (or as a magnitude with an explicit direction). Convert to kilowatt-hours only at a defined calculation boundary (`1 kWh = 1,000 Wh`); do not use binary floating-point values for stored quantities.
- Represent posted money as an integer number of currency minor units, accompanied by a currency code and explicit minor-unit exponent. Do not assume every currency has two decimal places.
- Represent rates with fixed-precision integers and a declared scale, or with an exact numerator and denominator. For example, if `rateAtomsPerKWh` is measured in minor units per kWh multiplied by `rateScale`, an unrounded amount is `rateAtomsPerKWh * deliveredWh / (1,000 * rateScale)`.
- Define and version the rounding mode and residual-allocation procedure before posting. Rounding each buyer and seller independently can create an imbalance; peer buyer debits in minor units must equal seller gross credits. A possible approach is to calculate the interval gross once and allocate residual minor units deterministically, but the rounding mode and allocation rule have not been selected.
- Store the applied rate, scale, currency metadata, quantities, rounded amounts, and calculation version with the settlement so that a later calculation does not depend on changed configuration.

## Idempotency, corrections, and auditability

Use a stable settlement idempotency key based on the market and interval, award revision, meter revision, applicable tariff and fee policy versions, and calculation version. Enforce uniqueness at posting. A retry with the same key and same input hash returns the existing result; reuse of the key with different inputs is a conflict, not an overwrite. Ingestion of source award and meter events should also be idempotent by their stable event IDs.

Corrections use a new settlement revision and append-only entries linked to the affected entries and source evidence. A full reversal followed by a corrected posting, or a delta adjustment, may be chosen as the correction mechanism; either must preserve the original history and keep the journal balanced. A simulated buyer credit is an accounting adjustment, not a payment refund. Disputed or incomplete intervals should be visibly held or flagged under a selected policy, not silently finalized.

Keep an audit trail of source IDs and revisions, policy and algorithm versions, input hashes, settlement and correction IDs, actor/process, timestamps, and dispute evidence references. Changes to tariffs or fee configuration must not silently rewrite an already posted interval.

## Service boundaries

The market allocator supplies final award snapshots and the peer clearing price. The simulated dispatch/metering component supplies revisioned readings with source attribution. Configuration supplies the interval tariff, fee policy, and currency metadata. A settlement component can then act as a deterministic calculation boundary that emits a reconciliation result and balanced simulated journal entries. The ledger is the source for simulated balances and statements; it must not call a payment provider, initiate transfers, or issue grid commands.

No corresponding backend interfaces or settlement implementation were found in the repository at the time this document was prepared; these are proposed integration seams, not descriptions of existing code.

## Open policy choices

Resolve these with the product and relevant workstreams before treating the model as finalized:

- Currency, minor-unit exponent, supported currencies, and maximum rate precision.
- Rounding mode, point of rounding, and deterministic residual allocation.
- Platform-fee payer or payers, calculation basis, timing, and any tax treatment.
- Meter finalization rules, late or missing readings, and dispute window.
- Whether and how the simulation models grid losses.
- Treatment of shortfalls, excess generation, unmatched awards, and meter mismatches, including how utility fallback interacts with those cases.
- Whether to display simulated provider payout status, without implying that a payout occurred.
