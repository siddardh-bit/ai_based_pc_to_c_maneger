# Backend architecture: residential energy marketplace

**Status:** v0 design proposal; not implemented
**Scope:** jurisdiction-neutral simulation of community energy exchange
**Baseline evidence:** before these design docs were added, repository inspection found only the project-title README and no backend, API, test suite, or architecture specification.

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

### Context and container boundaries

These are logical boundaries, not a required process/container deployment:

| Boundary | Responsibility | Must not do |
|---|---|---|
| Marketplace UI | Collect user commands and display persisted market/decision/settlement state. | Decide allocations, trust agent output, or claim simulated values are physical measurements. |
| Backend API | Authenticate the caller, authorize home access, validate requests, and invoke application services. | Call payment rails, a utility, or grid controls in v0. |
| Application/domain layer | Own state transitions, deterministic clearing, allocation invariants, and simulation rules. | Delegate clearing or authorization to an LLM. |
| Relational persistence | Store current state, immutable run snapshots, audit history, and simulated ledger. | Treat a notification or uncommitted event as authoritative state. |
| Scheduler/worker | Open/close intervals, run clearing, and generate simulated readings/settlement with durable retry. | Depend on an in-memory timer as the sole record of work. |
| Agent coordinator | Request forecasts/recommendations and turn them into traceable, typed proposals. | Write domain state without backend validation and approval policy. |
| Model endpoint | Provide configured model inference behind a server-side adapter. | Receive data until data-sharing and egress policy are approved. |
| Notification/event delivery | Publish committed updates to clients or other internal components. | Become a second source of truth or expose private prompts/reasoning. |

The API and domain layer may share a deployment unit initially; a worker may be a separate process if operationally useful. The model endpoint's runtime/network boundary is not established by its loopback URL. Real utility, grid, payment, and physical-meter systems are outside the v0 container diagram.

```mermaid
flowchart LR
  User[Participant or reviewer] --> UI[Marketplace UI]
  UI --> API[Authenticated backend API]
  API --> App[Application services]
  App --> Domain[Deterministic domain functions]
  Domain --> DB[(Relational state and audit)]
  Worker[Durable scheduler/worker] --> App
  App --> Outbox[(Transactional outbox)]
  Outbox --> UI
  App --> Coordinator[Agent coordinator]
  Coordinator --> Model[Configured model endpoint]
  Config[Fallback tariff configuration] --> Domain
  Domain -. simulated entries only .-> DB
```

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

### Data-contract rules

- Represent each delivery interval as a half-open UTC range `[start, end)` of exactly 15 minutes. Use UTC for identity and ordering; convert to a participant's display timezone only in presentation.
- Give mutable records stable IDs and monotonically increasing versions. Include interval, owner, unit, source, and timestamps where applicable.
- Distinguish forecast, allocation, simulated meter reading, and settlement data in both storage and API names. A forecast is an estimate; a simulated reading is generated output, not a sensor value.
- Resolve a home identifier from the route only after checking the authenticated principal's membership. Do not accept a client-supplied actor identity as proof of ownership.
- Treat tariff, platform-fee, algorithm, and other configuration values as versioned inputs to a clearing run, so a replay uses the same snapshot.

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

### Deterministic interface

The clearing interface should be a typed pure function, conceptually:

```text
clear(input: FrozenIntervalSnapshot, algorithmVersion: string)
  -> Result<ClearingResult, ClearingValidationError>
```

`FrozenIntervalSnapshot` contains the interval boundaries, valid demand plans, eligible forecasts/offers, and pinned configuration versions. `ClearingResult` contains the input hash, algorithm version, community allocations, offer dispositions, uniform community price (when defined), fallback allocations/tariff, flexible curtailment, unmet essential demand, and reconciliation totals. It should not contain side effects or model-generated free-form actions.

For identical canonical inputs and algorithm version, the function must return identical output. Use deterministic tie-breaking only after the product selects a fairness policy; stable IDs can make an algorithm repeatable but do not by themselves make it fair. Use fixed-scale decimal arithmetic and explicit rounding rules once the currency/precision policy is chosen.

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

### Contract and authorization details

| Operation | Required input | Important server checks |
|---|---|---|
| Submit offer | Interval ID, quantity, ask price, idempotency key | Caller may offer for the home; interval accepts input; quantity and price are valid; interval has not locked inputs. |
| Submit demand plan | Home ID, interval, essential and flexible quantities, idempotency key | Caller is a home member; interval is open; quantities are nonnegative and use supported units. |
| Submit generation forecast | Home/asset, interval, available quantity, source and validity times, idempotency key | Caller is authorized; forecast is within asset/configured bounds and not expired; provenance is recorded. |
| Approve/reject decision | Decision request ID, expected version, decision idempotency key | Caller has review permission; the request is pending and unexpired; approval applies only to the exact proposal version. |
| Read market/result | Interval or home ID and optional cursor | Caller can read that interval/home; pagination is bounded; unpublished internal fields are not exposed. |

For mutating requests, store the idempotency key scoped to principal and operation together with a request-body hash and result. Repeating the same key and body returns the original result; repeating the key with a different body returns `409 Conflict`. Use an expected version/`If-Match` for edits and approvals so concurrent clients cannot silently overwrite one another. State-changing commands should return the resulting resource/version, not a success-only boolean.

The internal agent proposal contract should be narrower than the public API: proposal type, target resource, input snapshot/version, schema version, expiry, provenance, and structured proposed values. Do not allow arbitrary SQL, arbitrary tool execution, or unbounded natural-language instructions to mutate state.

## 6. Persistence, scheduling, and events

Keep canonical current state in relational tables, with unique constraints for interval-scoped submissions and idempotency records. Preserve clearing snapshots/results, decision/audit events, and settlement ledger entries as immutable history. A full event-sourcing architecture is not required for v0.

At interval cutoff:

1. Lock eligible inputs and persist an immutable snapshot, including the applicable tariff/fee configuration and algorithm version.
2. Enqueue a durable clearing job. Workers claim jobs safely and process retries idempotently; avoid relying on an in-memory timer as the sole schedule.
3. Run deterministic clearing and, in one transaction, store the complete run, allocations, audit event, and outbox event. Never expose a partial result as final.
4. Publish notifications from the outbox only after commit. Generate simulated readings/settlement from the committed result using idempotent jobs.

The UI event stream is a projection of persisted events, not an authority. Include sequence IDs/cursors so reconnecting clients can replay and deduplicate. Do not send raw prompts or private agent reasoning to the UI. Notifications may be delayed or duplicated; clients should refresh authoritative resources when necessary.

### Transaction and retry guarantees

- Lock or version-check the interval when freezing inputs so late submissions cannot race the cutoff.
- Persist a complete clearing result, allocations, audit record, and outbox event atomically. If computation or persistence fails, leave the interval visibly retryable and do not publish partial allocations.
- Pin the configuration snapshot, algorithm version, and input hash to the run. Retries reuse them; a new configuration requires an explicit new run/revision.
- Give scheduled jobs and outbox events stable IDs and unique constraints so duplicate delivery cannot create a second clearing run or settlement.
- Create settlement entries idempotently from the final allocation snapshot. Do not mutate a completed ledger silently; record a superseding adjustment if a future policy allows corrections.

## 7. AI/model boundary and observed endpoint

Agents can forecast or recommend through a typed proposal interface. A proposal should identify its target, schema version, source, input snapshot/version, expiry, and structured payload. Treat model output as untrusted: validate its schema and business constraints on receipt, then re-check authorization, resource version, lifecycle state, and limits immediately before any write. Important decisions wait for the applicable human approval. Model confidence is metadata, not validation.

The user-specified base URL is `http://localhost:20128/v1`. At the time of the assigned-environment check (2026-12-10), fresh safe probes found:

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

### Security and failure behavior

- Keep model credentials and service configuration on the backend; never place them in browser bundles or API responses.
- Use an explicit outbound network policy. A configured loopback base URL is not sufficient evidence that the endpoint itself cannot proxy or redirect to a remote service. If local-only inference is a requirement, verify and enforce that boundary at the service/network layer before sending household data.
- Apply request-size limits, schema validation, authorization checks, and appropriate rate limits to public and internal endpoints. Internal worker/proposal operations require service authentication and least privilege.
- Treat malformed, stale, unauthorized, or out-of-range data as an explicit error. Do not catch broadly and return a success-shaped default. Do not replace a failed forecast, clearing result, tariff, or settlement with an invented value.
- Retry only transient failures with bounded backoff and observable attempt state. Permanent validation or policy failures should stop and require corrected input or operator action.
- Redact tokens and minimize household-level usage data in logs. Keep detailed prompt/response retention off unless explicitly required and approved.

### Observability

Carry a correlation/request ID through API, decision, interval, worker, outbox, and settlement records. Emit structured events for state transitions, including actor type (participant, reviewer, system, or agent proposal), object ID/version, and outcome. Avoid logging secrets, full prompts, or more household data than needed.

Monitor:

- scheduled/open/late/failed intervals and worker age/retry count;
- clearing duration, input snapshot hash, algorithm version, validation failures, and deterministic replay mismatches;
- offered, accepted, partially accepted, rejected, fallback, curtailed-flexible, and unmet-essential quantities;
- outbox lag, duplicate suppression, stream reconnect/replay behavior, and settlement reconciliation;
- stale/missing forecasts, proposal validation/approval/rejection/expiry, and endpoint availability without treating model output as ground truth.

Alert on invariant violations and stuck intervals; do not alert solely because a model recommendation differs from a human decision.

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

## 10. Test and acceptance criteria

These are proposed acceptance checks for a future implementation; no executable backend or test suite exists in this repository yet.

### Domain and clearing

- Two runs with the same canonical frozen input and algorithm version produce byte-for-byte equivalent normalized results.
- Every generated interval is exactly 15 minutes and interval identity is stable across retries and display timezones.
- Tests cover full, partial, and zero offer acceptance; cost ordering; essential-before-flexible allocation; and flexible curtailment before essential demand is left unmet.
- Tests assert that peer sellers share the selected uniform price, while fallback tariff and platform-fee entries remain separate. The formula, fairness rule, and fallback ordering must be selected before expected price values can be asserted.
- Reconciliation tests verify that accepted community energy never exceeds valid offers and all demand/source quantities balance under the approved loss and fallback rules.
- Missing, expired, malformed, or conflicting inputs fail visibly; no hidden default or partial success is emitted.

### API, persistence, and worker behavior

- Authorization tests deny cross-home reads/writes and unauthorized approvals; stale versions and invalid lifecycle transitions return conflicts.
- Repeating an idempotent request with the same key/body causes one state transition; a different body under the same key is rejected.
- A worker retry or duplicate outbox delivery does not produce a second clearing run, allocation set, meter simulation, or settlement.
- Failure between computation and commit leaves no partially published result; events are visible only after transaction commit.
- Event-stream reconnect with a cursor replays committed events and clients can deduplicate them. The stream never exposes raw prompts or private reasoning.
- API contract tests verify decimal-string precision, interval boundaries, units, documented status codes, and simulated-data labels.

### AI, privacy, and operational boundary

- Invalid, stale, oversized, unauthorized, or policy-violating agent proposals cannot write state; a pending human approval is bound to the exact proposal and input version.
- Logs/audit records preserve enough provenance for review without leaking credentials, prompts, or unnecessary household usage.
- Endpoint tests verify only the configured API contract. If a local-only egress guarantee is adopted, add a separate network/service test proving that inference cannot be routed remotely; a successful loopback HTTP response is not that proof.
- Operational checks cover scheduler recovery, bounded retry, alerting on stuck intervals, and an operator-readable failure reason.

The integration gate should remain blocked on the open policy decisions above and on the two additional user inputs. Passing technical tests cannot decide those product policies or establish jurisdictional compliance.
