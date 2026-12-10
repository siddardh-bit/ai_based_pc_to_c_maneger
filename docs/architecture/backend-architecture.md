# Backend architecture: residential energy marketplace

**Status:** v0 design proposal; not implemented
**Scope:** jurisdiction-neutral simulation of community energy exchange
**Evidence:** repository inspection found only the project-title README and no existing backend, API, tests, or application architecture.

## 1. Confirmed v0 decisions

The following are product constraints, not implementation suggestions:

- The product simulates residential prosumers and community energy exchange; it does not execute real trades.
- A delivery interval is 15 minutes (96 intervals per 24-hour day).
- There are no batteries or other storage in v0.
- Dispatch is cost-first. Essential demand is protected ahead of flexible demand; flexible load is curtailed first when supply is insufficient.
- Providers may be partially accepted.
- Accepted community sellers receive a uniform peer clearing price.
- Utility/grid fallback uses a separate configurable tariff. The platform fee is separate from peer and fallback charges.
- AI agents may recommend or forecast. A coordinator mediates and records decisions; important changes may require human approval.
- Real payments, utility integrations, grid commands, and jurisdiction-specific rules are out of scope.

Everything below is a proposed technical design. Policy questions that have not been answered are called out explicitly rather than assigned hidden defaults.

## 2. Proposed architecture

Use a small modular backend with four boundaries:

1. **HTTP/API layer** authenticates callers, validates request shape, scopes access to homes, and translates domain errors to stable HTTP responses.
2. **Application services** coordinate use cases such as submitting an offer, locking an interval, requesting an agent proposal, clearing, and simulating settlement.
3. **Domain services** own interval and offer state transitions, invariants, and a pure deterministic clearing function. The clearing function has no database, network, or model dependency.
4. **Persistence and workers** use a transactional relational database as the source of truth, plus durable scheduled jobs and an outbox for asynchronous work and notifications.

Keep v0 as a modular service rather than introducing microservices or a distributed event platform without demonstrated scale needs. The API, UI, agent coordinator, scheduler, and clearing engine must not maintain competing copies of authoritative market state.

## 3. Domain model

| Record | Purpose and key data |
|---|---|
| `User`, `HomeMembership` | Identity reference, home membership, and authorization scope. Identity-provider and exact role names remain open. |
| `Home`, `GenerationAsset` | A participating residence and its simulated generation capability. No storage asset is defined in v0. |
| `DemandPlan` | Home and interval demand split into `essentialKwh` and `flexibleKwh`; version and submission time. |
| `GenerationForecast` | Home/asset, interval, forecast quantity, source/provenance, produced time, expiry, and input/version reference. Forecasts are not measurements. |
| `Offer` | Provider/home, interval, offered quantity, ask price, version, submission time, and lifecycle state. |
| `MarketInterval` | UTC interval start/end, collection cutoff, lifecycle state, market configuration version, and algorithm version. |
| `ClearingRun` | Immutable frozen input/config snapshot reference, snapshot hash, algorithm version, output totals, price result, and run status. |
| `Allocation` | Per-interval energy allocation, source and destination, quantity, and whether it is community supply or utility fallback. |
| `DecisionProposal` | Typed agent/system recommendation, target, input version, provenance, expiry, validation/approval state, and final outcome. |
| `SimulatedMeterReading` | Simulated per-home interval quantity and source. Must never be represented as a physical meter reading. |
| `SimulatedSettlement`, `LedgerEntry` | Non-payable accounting projection with separate peer charges/credits, fallback tariff charges, and platform-fee entries. |
| `AuditEvent`, `OutboxEvent`, `ScheduledJob` | Append-only decision/change record, durable publication work, and retryable interval tasks. |

Use `kWh` per interval for energy quantities, explicit price-per-energy units, UTC instants for interval identity, and decimal strings at API boundaries. A currency and precision policy must be configured before settlement values are meaningful; no currency or jurisdiction is assumed here.

### State transitions

- **Interval:** `planned → open → inputs_locked → clearing → cleared → published → simulated_settlement_complete`. A failed run is visible and retryable against the same frozen inputs; it must not produce a success-shaped partial settlement.
- **Offer:** `draft → submitted → locked → accepted | partially_accepted | rejected`. A submitted offer may be withdrawn only before cutoff.
- **Decision proposal:** `proposed → validated → awaiting_human | approved → applied`, or `rejected | expired`. Automatic application is allowed only under an explicit, reviewed policy; approval thresholds are not defined yet.
- **Simulated reading/settlement:** generated from a completed interval result and versioned as simulation data. Corrections, if needed, should be explicit superseding records with an audit trail, not silent edits.

## 4. Clearing and settlement boundary

Expose the domain operation conceptually as:

```text
clear(frozenIntervalSnapshot, algorithmVersion) -> ClearingResult
```

The function validates its input, uses deterministic ordering and arithmetic, and returns an immutable result. It does not call an LLM, database, utility, grid, or payment service. Pinning the input snapshot and algorithm version makes retries and later explanations reproducible.

At a minimum, enforce these invariants:

- Accepted quantity for an offer cannot exceed the submitted quantity; partial acceptance is a first-class outcome.
- Essential demand is allocated ahead of flexible demand. Any flexible curtailment and unmet essential demand are explicit result fields.
- Energy quantities balance across community supply, utility fallback, curtailment, and any unserved demand according to the final v0 accounting rule.
- The peer clearing price is uniform for accepted community sellers. Its formula is not yet decided.
- Utility fallback is a distinct source at its configured tariff and is not reported as a community sale. Whether the fallback tariff competes with peer asks in cost-first dispatch is not yet decided.
- Platform fees are represented separately from seller proceeds and fallback charges. Their payer, basis, and timing are not yet decided.

Do not silently choose equal-price tie-breaking, allocation fairness between homes, network-loss assumptions, or how essential demand is handled when fallback cannot cover it. These choices affect outcomes and need explicit product decisions.

## 5. Proposed API surface

Start with resource-oriented `/api/v1` routes. This is a proposal, not an existing API:

| Route | Purpose |
|---|---|
| `GET /api/v1/market-intervals?from=&to=&cursor=` | List interval state and published results. |
| `GET /api/v1/market-intervals/{intervalId}` | Read interval lifecycle, configuration version, and outcome summary. |
| `POST /api/v1/market-intervals/{intervalId}/offers` | Submit a provider offer before cutoff. Provider identity is derived from the authenticated caller and checked against home membership. |
| `POST /api/v1/homes/{homeId}/demand-plans` | Submit essential/flexible demand by interval. |
| `POST /api/v1/homes/{homeId}/generation-forecasts` | Submit a forecast with provenance and freshness metadata. |
| `GET /api/v1/market-intervals/{intervalId}/allocations` | Read published community and fallback allocations. |
| `GET /api/v1/homes/{homeId}/meter-readings` | Read explicitly simulated interval readings. |
| `GET /api/v1/settlements/{settlementId}` | Read simulated ledger lines; no payment is initiated. |
| `POST /api/v1/decision-requests/{requestId}/approve` and `/reject` | Record an authorized human decision. |
| `GET /api/v1/market-intervals/{intervalId}/events?cursor=` | Optional server-sent event stream for persisted status/result updates. |

Interval closing/clearing and agent proposal intake should be worker/coordinator-only operations, not public routes. Exact internal transport is an implementation choice.

### Minimal request and response shape

An offer request contains an interval reference, `quantityKwh`, and `askPricePerKwh`; a demand plan contains an interval reference plus `essentialKwh` and `flexibleKwh`; a forecast contains `availableKwh`, `source`, `producedAt`, and `expiresAt`. Decimal quantities/prices are strings to avoid binary floating-point ambiguity. Currency and precision are explicit configuration, not inferred defaults.

Mutations require an `Idempotency-Key`. Updates also carry an expected resource version (or equivalent `If-Match` value). A created offer can return `201 Created` with a resource location and a `data` envelope. Errors use a consistent shape such as `{ "error": { "code": "...", "message": "...", "details": [] } }`.

Recommended status mapping: `401` unauthenticated, `403` unauthorized for the resource, `404` missing resource, `409` stale version/state or same idempotency key with a different body, `422` semantically invalid values, and `503` retryable dependency failure with `Retry-After`. List endpoints should use cursor pagination as histories grow.

## 6. Persistence, scheduling, and events

Keep canonical current state in relational tables, with unique constraints for interval-scoped submissions and idempotency records. Preserve clearing snapshots/results, decision/audit events, and settlement ledger entries as immutable history. A full event-sourcing architecture is not required for v0.

At interval cutoff:

1. Lock eligible inputs and persist an immutable snapshot, including the applicable tariff/fee configuration and algorithm version.
2. Enqueue a durable clearing job. Workers claim jobs safely and process retries idempotently; avoid relying on an in-memory timer as the sole schedule.
3. Run deterministic clearing and, in one transaction, store the complete run, allocations, audit event, and outbox event. Never expose a partial result as final.
4. Publish notifications from the outbox only after commit. Generate simulated readings/settlement from the committed result using idempotent jobs.

The UI event stream is a projection of persisted events, not an authority. Include sequence IDs/cursors so reconnecting clients can replay and deduplicate. Do not send raw prompts or private agent reasoning to the UI. Notifications may be delayed or duplicated; clients should refresh authoritative resources when necessary.

## 7. AI/model boundary and observed endpoint

Agents can forecast or recommend through a typed proposal interface. A proposal should identify its target, schema version, source, input snapshot/version, expiry, and structured payload. Treat model output as untrusted: validate its schema and business constraints on receipt, then re-check authorization, resource version, lifecycle state, and limits immediately before any write. Important decisions wait for the applicable human approval. Model confidence is metadata, not validation.

The user-specified base URL is `http://localhost:20128/v1`. Fresh safe checks from the assigned environment found:

- `GET /v1/models` succeeded and returned an OpenAI-style list (`object: "list"` with a `data` array of 944 entries).
- `OPTIONS /v1/chat/completions` returned `204`.
- No prompt was sent in this fresh probe. These checks do **not** establish chat-completions POST compatibility, authentication requirements, or where the model service routes inference.
- An earlier handoff recorded one successful minimal POST to the endpoint using a model ID discovered at runtime and no authorization header. That result also does **not** prove that the service cannot proxy to a remote provider.

Keep the base URL configurable for the backend runtime, require an explicitly configured or operator-selected model ID rather than hardcoding one, and configure authentication only as required by the actual service. A loopback URL is not proof of local-only egress; verify service/network behavior separately before sending household data. `localhost` is relative to the backend process/container, not necessarily the user's browser or host machine. Keep model credentials server-side.

## 8. Authorization, validation, failures, and observability

- Scope reads and writes to authenticated home membership; keep operator and human-review permissions separate. The identity provider and final role model remain open.
- Validate 15-minute interval alignment, nonnegative quantities, supported units, offer/forecast bounds, cutoff state, ownership, and current versions at the application boundary and again at commit.
- Store idempotency key, principal, route, request hash, and result. Repeating the same key/body returns the original outcome; reusing the key with a different body is a conflict.
- Fail explicitly on stale/missing required inputs. Retry transient worker/dependency failures with bounded backoff and durable status; do not silently substitute a forecast, price, or settlement.
- Use structured logs and metrics keyed by request ID, interval ID, and clearing-run ID. Track late/failed intervals, retries, stale forecasts, validation/conflict rates, quantity-balance checks, curtailment, fallback use, and settlement reconciliation.
- Minimize household data in logs and agent prompts. Audit who proposed, approved, rejected, or applied each material change without storing unnecessary sensitive content.

## 9. Integration risks and open decisions

Keep these unresolved until product decisions and the user's two additional inputs are available:

1. **Peer price and fairness:** uniform price formula; tie-breaking for equal-priced offers; allocation policy among homes at the same demand priority.
2. **Fallback and essential demand:** whether fallback tariff participates in cost-first comparison with community asks; fallback capacity; outcome when essential demand remains unmet.
3. **Physical accounting assumptions:** same-home self-generation/load netting, self-trading rules, and network losses.
4. **Money simulation:** currency, precision/rounding, platform-fee payer/basis/timing, and treatment of tariff changes. No tax or jurisdiction rules are assumed.
5. **Human oversight:** which decisions are “important,” who may approve them, and whether any proposals can ever be auto-applied.
6. **Forecasts and simulated readings:** freshness/missing-input policy, forecast acceptance limits, and reproducible meter-simulation method.
7. **Privacy and model routing:** endpoint authentication, service egress/proxy behavior, retention, and which household fields may be sent to a model.
8. **Time and communications:** UTC is proposed for interval identity with local time for display; confirm this if user workflows require another convention. Select any notification channel separately; it must not become the source of truth.

No real payment, utility, grid, or trading integration belongs in this v0 design.
