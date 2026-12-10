# Agent Communication Protocol

## Status, scope, and terminology

This document is a detailed design proposal for communication among residential prosumer agents, a coordinator, and deterministic marketplace components. It is not an implemented contract: this repository currently has no application code or existing interface definitions. Transport, persistence, authentication, and exact API shapes remain open.

The scope is a jurisdiction-neutral residential prosumer **simulation**. This proposal authorizes no real trading, payments, or grid commands. The words **MUST**, **SHOULD**, and **MAY** describe recommended protocol requirements, not decisions already implemented or approved.

## Confirmed product decisions

| Area | Confirmed |
|---|---|
| Market context | Jurisdiction-neutral residential prosumer simulation |
| Delivery | 15-minute intervals, nominally 96 intervals per day |
| Allocation priorities | Cost-first; protect essential demand; curtail flexible load first |
| Storage | No batteries in v0 |
| Community supply | Provider offers may be partially accepted; accepted peer supply is settled at one uniform clearing price |
| Other charges and supply | Utility fallback uses a separate configurable tariff; platform fee is separate |
| Agents and oversight | Each participant has an AI agent; a coordinator mediates, records debates and decisions, and escalates important decisions to a human |
| Model endpoint | User specified `http://localhost:20128/v1` for local model access |

These decisions do not determine jurisdiction-specific market rules, tariff values, units, market calendar, or cutoff times. “Nominally 96” describes a standard 24-hour day at 15-minute resolution; treatment of daylight-saving transitions and local market days needs an explicit calendar decision.

## Architecture and trust boundaries

The coordinator is the single authority for accepting inputs, ordering events, freezing a run's input snapshot, escalating decisions, and committing a validated allocation. Agents exchange typed proposals through it rather than directly changing shared state. The optimizer is deterministic and has no write authority. The settlement component is a simulator and has no payment rail.

```mermaid
flowchart LR
  PA[Participant agents] -->|scoped commands| C[Coordinator API]
  UI[UI and human reviewer] -->|authorized actions| C
  C --> V[Auth and schema validation]
  V --> J[Event journal and run state]
  J -->|frozen snapshot| O[Deterministic optimizer]
  O --> G[Policy and result validator]
  G -->|commit| J
  J -->|read model and events| UI
  J --> S[Settlement simulator]
  C --> M[Advisory model adapter]
  M -->|configured loopback endpoint| L[Local model service]
  M -. proposals only .-> C
```

The diagram is a logical boundary proposal, not a deployment topology. The model path is advisory: model responses return to the coordinator as untrusted data and cannot bypass validation or commit. Neither the model adapter nor the simulated settlement component receives credentials or capabilities for real-world side effects.

### Component responsibilities

| Component | Proposed responsibility and boundary |
|---|---|
| Participant agent | Submit forecasts, needs, and offers only for its authenticated participant; provide non-binding analysis |
| Coordinator | Authenticate and authorize commands; sequence the run; freeze inputs; record debate and decisions; initiate escalation; publish committed outcomes |
| Optimizer | Consume a frozen, validated snapshot and versioned policy; return a candidate allocation and price breakdown; cannot directly commit |
| Validator | Deterministically check optimizer output against schema, participant limits, essential-load protection, flexible-load priority, and configured policy |
| Settlement simulator | Consume committed allocations and interval-delivery outcomes; create simulation records only; no payment rail |
| UI and human reviewer | Read coordinator-owned state and submit explicitly authorized actions or decisions; cannot impersonate agents |
| Local model adapter | Return advisory text or structured proposals to an authorized caller; no direct access to commit, settlement, payment, or grid-control operations |

## Protocol and data conventions

### Time and interval semantics

- Represent timestamps as RFC 3339 instants in UTC, with a trailing `Z`. Do not use a local wall-clock timestamp as the sole ordering or identity of an interval.
- Model delivery windows as half-open intervals `[start, end)`. A standard interval has a 15-minute elapsed duration; adjacent windows meet exactly without overlap.
- Include the market calendar/timezone identifier as configuration metadata. Convert local schedules to explicit UTC instants before creating a run. Do not silently skip or duplicate an interval during a daylight-saving transition.
- The coordinator assigns `received_at` and the run sequence. A sender's `occurred_at` is useful provenance, not proof of receipt time and not a way to backdate a submission.

### Quantities, prices, and versions

Every quantity and price MUST carry an explicit unit and be checked against the market configuration. Canonical energy units, currency, precision, rounding, and allowed ranges remain open choices. Use decimal-safe representations for energy and money; do not rely on binary floating-point serialization for authoritative settlement values.

Every run MUST reference immutable versions of its policy, input snapshot, optimizer, and relevant configuration. A configuration or policy change creates a new version and MUST NOT silently change the interpretation of a frozen or committed run.

## Event envelope

Persist accepted state changes as typed, versioned events. An incoming command is not yet an event: the coordinator authenticates and validates it, assigns the authoritative event ID, receipt timestamp, and run sequence, then records either an accepted event or a machine-readable rejection. The precise wire transport is open.

The following illustrative accepted-event envelope is not a committed API schema:

```json
{
  "schema_version": "1.0",
  "event_id": "evt_01JEXAMPLE0001",
  "event_type": "ParticipantOfferSubmitted",
  "market_run_id": "run_01JEXAMPLE0001",
  "interval": {
    "start_utc": "2030-01-01T00:00:00Z",
    "end_utc": "2030-01-01T00:15:00Z",
    "market_timezone": "Etc/UTC"
  },
  "sender": {
    "principal_id": "principal_agent_42",
    "role": "participant_agent",
    "participant_id": "participant_42"
  },
  "revision": 3,
  "run_sequence": 18,
  "occurred_at": "2030-01-01T00:01:00Z",
  "received_at": "2030-01-01T00:01:02Z",
  "correlation_id": "run_01JEXAMPLE0001",
  "causation_id": null,
  "idempotency_key": "run_01JEXAMPLE0001:participant_42:offer:3",
  "expires_at": "2030-01-01T00:05:00Z",
  "policy_version": "policy-v1",
  "payload": {
    "offered_quantity": {
      "value": "1.250",
      "unit": "kWh"
    },
    "minimum_price": {
      "value": "0.1800",
      "unit": "configured_currency_per_kWh"
    }
  },
  "provenance": {
    "source": "participant_agent",
    "agent_run_id": "agent-run-...",
    "model_id": "configured-model-id"
  }
}
```

Example values and units are illustrative only; they do not establish canonical units, a tariff, or a required identifier format. The `sender` fields are recorded identity claims derived from the authenticated security context, not trusted claims from a request body. The coordinator assigns the event ID, `received_at`, and `run_sequence`. A client-provided idempotency key is used for deduplication but does not confer authority.

| Field | Semantics and validation |
|---|---|
| `schema_version` | Version of the envelope and payload contract; reject unsupported versions explicitly |
| `event_id` | Coordinator-assigned immutable ID for an accepted event; unique within the event store |
| `event_type` | Allowlisted type selecting the payload schema and permitted state transition |
| `market_run_id`, `interval` | Identify exactly one run and delivery window; the interval must match the run configuration |
| `sender` | Principal, role, and participant scope derived from authenticated credentials |
| `revision` | Monotonic participant-specific revision for the relevant input family and interval |
| `run_sequence` | Coordinator-assigned total order within a run; gaps or conflicting sequence values are integrity errors |
| `occurred_at`, `received_at` | Sender-claimed event time and server receipt time, both UTC; only receipt time is authoritative for cutoff checks |
| `correlation_id`, `causation_id` | Link related work and identify the event/command that directly caused this event |
| `idempotency_key` | Stable request identity used to return the original result on retry |
| `expires_at` | Optional freshness deadline; must not extend past run policy or interval validity |
| `policy_version` | Immutable policy reference used to interpret the event; not a user-editable instruction |
| `payload` | Strictly typed, event-specific data with explicit units and semantic validation |
| `provenance` | Bounded source metadata; do not store secrets or assume model-generated metadata is truthful |

Rejected commands SHOULD have a separate response/audit record with the caller's correlation/idempotency data, rejection code, and server time. Do not persist malformed content as if it were an accepted business event.

## Event types and run state machine

### Candidate event catalog

The catalog is a proposal. Each event has a strict payload schema, allowed producer, precondition, and state effect.

| Event | Producer | Preconditions and state effect |
|---|---|---|
| `MarketRoundOpened` | Coordinator | Creates a run for one interval under pinned configuration; state becomes `OPEN` |
| `IntervalForecastSubmitted` | Participant agent | Authorized participant, interval in `OPEN`, valid revision; updates that participant's forecast snapshot |
| `ParticipantIntentSubmitted` | Participant agent | Authorized participant, interval in `OPEN`; records demand classification/intent under configured policy |
| `ParticipantOfferSubmitted` | Provider's participant agent | Authorized provider, interval in `OPEN`; records available offer and constraints; partial acceptance is allowed |
| `InputSnapshotFrozen` | Coordinator | Input window closed; identifies the exact sorted event set and content digest; state becomes `FROZEN` |
| `AllocationProposed` | Optimizer via coordinator | Run is `FROZEN`; includes snapshot/config/policy references and deterministic result; state becomes `PROPOSED` |
| `AllocationValidated` | Validator via coordinator | Candidate passes deterministic checks; records validation version/results |
| `HumanReviewRequested` | Coordinator | Configured material condition or unresolved exception; run enters `ESCALATED` or an escalation substate |
| `HumanReviewResolved` | Authorized human reviewer | Records decision and rationale; cannot waive hard safety/schema constraints |
| `AllocationCommitted` | Coordinator | Candidate validated and any required review resolved; immutable market result; state becomes `COMMITTED` |
| `IntervalDeliveryRecorded` | Simulator/input adapter | Run is committed; records simulated delivered quantities and source |
| `SimulatedSettlementRecorded` | Settlement simulator via coordinator | Delivery inputs validated; records simulation ledger lines; state becomes `SETTLED` |
| `RunFailed` / `RunCancelled` | Coordinator | Explicit terminal reason and actor; no fabricated allocation or settlement |

Agent deliberation/proposal events MAY be retained for audit but MUST NOT themselves change allocation or run state. Avoid an open-ended event type that permits arbitrary state mutation.

### State transitions

Recommended primary run states:

```text
CREATED -> OPEN -> FROZEN -> OPTIMIZING -> PROPOSED -> VALIDATED -> COMMITTED -> SETTLED
                                      \-> ESCALATED -> (PROPOSED | FAILED | CANCELLED)
Any non-terminal state -------------------------------> FAILED or CANCELLED
```

`OPTIMIZING` and `VALIDATED` may be represented as derived states if the event store uses event projections. The accepted event stream remains the source of truth. A transition MUST be checked against the current version using a transaction or compare-and-swap; invalid transitions return a conflict and do not mutate state. `COMMITTED`, `SETTLED`, `FAILED`, and `CANCELLED` are terminal for that run; a correction uses a linked new run or explicitly versioned compensating event, never an in-place rewrite.

## Participants, identity, and authorization

Authenticate service-to-service and user actors with distinct principals. The mechanism (for example, mTLS, workload identity, or signed tokens) is an open implementation choice. Authorization is enforced by the coordinator/backend on every command and read; model output, payload fields, UI state, and transport topic membership are not authorization.

| Principal | Allowed | Not allowed |
|---|---|---|
| Participant agent | Submit its participant's interval forecast, intent, or offer; read its authorized status and public/shared market summary | Read another household's private inputs; edit frozen data; commit outcomes; settle or invoke external actions |
| Coordinator service | Authenticate, validate, sequence, freeze, request optimizer work, escalate, commit validated outcomes, publish read models | Bypass validation or claim an unreviewed proposal is committed |
| Optimizer service | Read the frozen input snapshot and policy; return a candidate with provenance | Write events, commit outcomes, access credentials, call payment/grid APIs |
| Validator service | Read candidate and snapshot; return deterministic pass/fail codes and evidence | Change inputs or override hard constraints |
| Settlement simulator | Read committed allocation and validated delivery inputs; write simulation ledger records via the coordinator | Initiate real payment, billing, trading, or grid control |
| UI/user | Read according to user role; submit explicit approvals, corrections, or configuration actions granted to that role | Impersonate an agent or service; directly write authoritative allocation state |
| Model adapter | Send approved advisory request to configured provider and return output to caller | Authenticate as a participant/coordinator, publish authoritative events, access unrelated secrets, or execute side effects |

Bind each participant agent principal to one participant in server-managed configuration. Derive sender identity and scope from credentials; compare any payload participant ID to that binding and reject mismatches. Human reviewers use separate user principals and permissions. Record who approved what and under which authority. Authorization policy must distinguish read scopes for household-private data from market-wide aggregates.

## Interval lifecycle and auction timing

There are nominally 96 15-minute delivery intervals in a standard day. The recommended v0 cadence is one configurable market round per delivery interval, not an adopted auction rule.

1. **Open:** Coordinator creates the run with interval, timezone/calendar reference, policy/config versions, and input-window schedule.
2. **Collect:** Participant agents submit versioned forecasts, intents, and provider offers before the configured cutoff. Each accepted submission is acknowledged with event ID, revision, receipt time, and current run state.
3. **Close and freeze:** At cutoff, coordinator atomically closes submissions and freezes a deterministic snapshot of accepted, non-expired inputs. Snapshot records included event IDs, revisions, configuration references, and a digest.
4. **Optimize:** Optimizer receives only the frozen snapshot and versioned policy. It returns a candidate; it cannot change the run.
5. **Validate and review:** Coordinator validates the optimizer result. Material exceptions or configured escalation triggers require human resolution before commit.
6. **Commit:** Coordinator commits one immutable allocation before the interval start. A run that misses its deadline must fail or enter explicit configured fallback/review behavior; it must not emit a late success as if on time.
7. **Simulate settlement:** After simulated delivery observations are available, simulator records delivered amounts and separate ledger lines for peer supply, utility fallback, and platform fee.

The cutoff instant, minimum lead time, optimizer deadline, retry budget, escalation deadline, and behavior on a missed deadline must be configuration values with validation and versioning. This document does not choose numeric values.

The interval is a half-open UTC window `[start, end)`. Convert local market calendars to explicit instants. Daylight-saving transitions can make the number of local-clock quarter-hour slots differ from 96; the market calendar owner must decide whether to use UTC-day intervals or a jurisdiction-specific local calendar. Never silently duplicate or omit a slot.

Allocation rules carried forward from product decisions: cost-first; essential demand is protected; flexible demand is curtailed first; batteries are absent in v0; provider offers may be partially accepted; accepted peer supply uses one uniform clearing price. Utility fallback uses a distinct configurable tariff and the platform fee remains a separate charge. Peer price, utility tariff, and fee must not be blended into one opaque price. The optimizer's exact tie-breaking, pricing formula, demand classification, and tariff defaults remain open and must not be inferred here.

## Schema and semantic validation

Validation happens in layers and fails closed before an event reaches the optimizer or authoritative state:

1. **Transport/authentication:** Trusted channel and valid credential; rate and body-size limits; no identity inferred from payload text.
2. **Envelope schema:** Supported schema version, known event type, required fields, types, field lengths, timestamp syntax, and allowed payload shape. Reject unknown critical fields or unsupported versions rather than silently reinterpret them.
3. **Authorization:** Principal may perform this event for this participant, run, and state.
4. **Temporal/state checks:** Interval matches the run; run is open; cutoff and expiry have not passed; revision is current; transition is allowed.
5. **Semantic checks:** Quantities are finite, non-negative and within participant/configured limits; units and currency match configuration; fields are internally consistent; offers and intents satisfy configured constraints.
6. **Policy checks:** Enforce essential-load protections, flexible-first curtailment, no-battery v0 boundary, and configured participant/system limits. Do not rely on the model or optimizer to enforce these alone.
7. **Result checks:** Independently verify optimizer output totals, offer acceptance bounds, price/fee separation, fallback accounting, participant bounds, and conservation/balance rules defined by the selected simulation model.

Return stable machine-readable error codes (for example `SCHEMA_UNSUPPORTED`, `UNAUTHORIZED_PARTICIPANT`, `RUN_CLOSED`, `REVISION_STALE`, `INPUT_EXPIRED`, `UNIT_MISMATCH`, `POLICY_VIOLATION`, `IDEMPOTENCY_CONFLICT`, `STATE_CONFLICT`). Include safe field-level detail, but do not echo private values or secrets. Exact numeric bounds and balance equations depend on the as-yet-unselected market model.

## Sequencing, consistency, and event delivery

The coordinator assigns a monotonically increasing `run_sequence` within each run after validation and authorization. Sequence assignment, event append, idempotency record, and run-state transition SHOULD be atomic. Consumers checkpoint their last applied sequence and detect duplicates or gaps; a gap triggers replay/resynchronization rather than speculative state advancement.

Use the event journal as the authoritative history and derive read models from it. A UI/event-stream projection may be eventually consistent, but every item should identify its event/run version and committed-vs-proposed state. Read APIs SHOULD expose a snapshot cursor or sequence so a consumer can fetch a snapshot and then continue without missing events. A reconnecting consumer resumes from its last acknowledged sequence; if retention has expired that cursor, the service returns a resync-required response and a fresh authorized snapshot.

There is one serialized commit per run. Concurrent commands that race the cutoff or commit must be resolved transactionally: either accepted before the freeze sequence or rejected as closed. Never accept two different committed allocations for the same run. Optimizer and validator work should be tied to the snapshot digest and policy version; a result for a superseded/different digest is rejected.

Transport may be request/response, a message broker, or a combination. The protocol depends on durable ordering and replay semantics, not on a specific vendor or delivery guarantee.

## Idempotency, retries, and replay

- Require an idempotency key for every state-changing command. Scope it to the authenticated principal, market run, command type, and revision as appropriate.
- Store the canonical request hash and outcome with the key. An identical retry returns the original status/result and event ID; reuse with a different payload returns `IDEMPOTENCY_CONFLICT`.
- Event IDs are immutable and globally unique within the selected store. Reprocessing an event must be safe and must not create another allocation or settlement line.
- Use a durable inbox for inbound commands and an outbox for notifications emitted after a committed transaction. If atomic inbox/outbox is not supported, document and test the consistency/recovery approach.
- Retry only transient failures (timeouts, temporary unavailability, throttling) with bounded exponential backoff and jitter, respecting the run deadline and provider retry hints. Do not retry permanent validation/auth failures without correcting the request.
- Exhausted retries create explicit failure state and an operational alert/escalation. Never substitute empty data, a default allocation, or a success-shaped response.
- Replay uses the original accepted event sequence, snapshot, policy/configuration versions, and component versions. Replay is read-only by default; side effects are disabled or deduplicated against original idempotency keys.
- A run replay whose implementation/policy versions are unavailable must be marked non-reproducible, not silently run with current versions.

Retry counts, backoff limits, retention windows, and service-level deadlines are open configuration decisions.

## Stale input and correction policy

Forecasts, intents, and offers are interval-scoped and carry participant-specific monotonic revisions. The coordinator accepts a new revision only while the run is `OPEN` and only if it is newer than the stored revision for that participant/input family. A repeated revision with identical content is idempotent; same revision with different content is a conflict. An older revision is rejected as stale.

An accepted input can also become stale by age or expiry. The exact freshness bounds are open choices. Before freeze, the configured policy may reject expired data or mark it unavailable; the optimizer must see the explicit state rather than treating missing data as zero or current. At freeze, the snapshot identifies exactly which version of each input was selected and why.

After freeze, input changes cannot alter the run. A correction is either rejected for that run or routed to a new run/interval under configured policy. After commit, no input correction may mutate the committed outcome; use a linked compensating record/new run if product requirements later allow it. Every correction must retain causation links and operator/human identity.

## Debate, decision authority, and escalation

Participant agents may debate, explain uncertainty, or suggest alternatives. Debate records are non-authoritative and must be separated from typed market inputs. The coordinator should time-box discussion, retain proposals and concise rationale with provenance, and send only validated structured data to the optimizer. LLM agreement or a majority vote is not consensus and cannot override deterministic policy.

The optimizer returns a proposal, not a decision. A separate deterministic validator checks it. The coordinator commits only after validation and required human review. Human approval cannot waive schema, identity, or hard safety constraints; policy changes require an explicitly authorized configuration/version change.

Escalation candidates include unresolved ambiguity, materially conflicting inputs, policy violations, repeated optimizer/validator failure, or a deadline at risk. The actual thresholds, urgency classes, timeout, and safe fallback behavior are open choices. An escalation record SHOULD contain run and snapshot references, trigger code, minimal relevant context, decision requested, deadline, assigned reviewer, status, response principal/time, decision, and rationale. Until resolved, the run remains pending or uses only an explicitly configured safe fallback; never imply that an unresolved proposal is committed.

Prompts, participant messages, retrieved material, and model outputs are untrusted. Treat instructions embedded in those contents as data, not authority. Parse structured model output against a strict schema; reject invalid or out-of-scope actions. No LLM-generated tool call may directly invoke payment, trading, billing, or grid-control operations.

## Privacy, audit, and retention

Maintain an append-only, access-controlled event and decision history sufficient to explain the simulation: actor/principal, event ID and sequence, run/interval, server timestamps, input snapshot digest and references, policy/configuration and optimizer/validator versions, validation result codes, escalation/approval records, committed allocation, and simulated settlement references. Keep event causation and correlation links. Generated rationales are evidence of what was proposed, not ground truth or proof of policy compliance.

Minimize household-level data in shared prompts and broad event payloads. Keep private participant inputs scoped to authorized readers; share only required aggregates with other participants and the UI. Do not place credentials, raw secrets, or unnecessary personal data in events, prompts, error responses, or logs. Protect event data at rest/in transit according to the eventual deployment's security design.

Retention duration, deletion, redaction, legal holds, audit-reader roles, and whether prompts/model responses are stored remain open decisions. Define them before production use. If deletion is required, specify how it interacts with the append-only audit model without pretending that pseudonymization is deletion. Audit exports must preserve stable IDs and versions while redacting unauthorized personal fields.

## Local model boundary

The specified base URL is `http://localhost:20128/v1`. A read-only check of `GET /models` returned an OpenAI-shaped model catalog. This establishes endpoint reachability and catalog-response compatibility only; chat/completion compatibility, the selected model, authentication requirements, and inference locality were not verified.

Configure base URL, model ID, timeouts, context limits, and any authentication explicitly. Do not assume an Ollama model name or that authentication is unnecessary. The adapter SHOULD allow only an explicitly approved loopback endpoint, reject unexpected redirects or non-loopback hosts, avoid automatic remote fallback, and disable outbound telemetry where configurable. A loopback URL alone does not prove that the local service does not proxy inference or telemetry remotely; independently verify egress behavior before claiming prompts remain on-device.

Treat model requests as disclosure of their prompt to the configured endpoint. Send only the minimum authorized context; do not include credentials or unrelated household data. Keep model version and request correlation in provenance where safe, but do not use model claims as proof of identity or compliance. Keep the provider replaceable and advisory-only. If the endpoint is unavailable, return an explicit unavailable/degraded state or use a deterministic non-LLM path; never silently route to a remote model.

## API and event-stream seams

These are logical interface boundaries, not fixed routes or a transport commitment:

| Interface | Request/response contract |
|---|---|
| Participant command ingress | Accept authenticated, participant-scoped forecast/intent/offer commands; return accepted event ID/revision/run state or stable validation/conflict error |
| Coordinator run control | Open/close runs, freeze snapshots, request optimization, trigger escalation, and commit only validated proposals; service-principal only |
| Optimizer adapter | Input: immutable snapshot reference/content, digest, policy/config version. Output: candidate allocation, price/fallback/fee components, optimizer version, deterministic result hash, diagnostics |
| Validator adapter | Input: candidate plus same snapshot/policy references. Output: pass/fail, stable error codes, checks/version; no mutation |
| Human review action | Input: authorized reviewer, escalation ID, decision and rationale. Output: accepted resolution or explicit rejection; cannot bypass hard validation |
| Settlement simulation adapter | Input: committed allocation and interval delivery data. Output: simulated ledger entries with idempotent references; no payment operation |
| Read API/event stream | Authorized run snapshots and ordered events with sequence/cursor, explicit state (proposed/committed), and replay/resync semantics |
| Model adapter | Input: minimal advisory prompt and configured model parameters. Output: untrusted proposal/text plus provider/model metadata; never an authoritative event by itself |

Commands should be distinct from event notifications. Read-only event consumers receive no command credentials by default. Every state-changing API and event consumer must follow the same authentication, authorization, idempotency, and semantic-validation rules.

## Open implementation choices

- Transport, event-store technology, transaction/outbox implementation, and exact API routes
- Authentication mechanism, principal provisioning, and participant-to-agent binding
- Canonical energy/currency units, numeric precision, rounding, and balance equations
- UTC run calendar vs local-market calendar and daylight-saving transition policy
- Auction cadence, cutoff and lead time, late-input handling, and run deadlines
- Essential/flexible classification owner and exact validation rules
- Optimizer tie-breaking/pricing formula, utility fallback configuration, fee accounting, and simulated-delivery inputs
- Human escalation thresholds, timeout, reviewer role, and safe fallback behavior
- Retry/backoff limits, event cursor retention, audit retention, deletion, and redaction policy
- Local model ID/auth configuration, completion API support, telemetry controls, and verified network egress

## Acceptance criteria for a future implementation

The protocol is ready to implement when the cross-workstream owners agree on the open choices and can demonstrate these behaviors:

1. A participant can submit only its own interval-scoped inputs; forged participant IDs, unauthorized reads, and unsupported roles are rejected.
2. UTC interval boundaries are unambiguous, adjacent intervals do not overlap, and configured local-calendar/DST behavior is tested.
3. Valid events pass envelope and semantic validation; stale, expired, malformed, out-of-range, and policy-violating inputs fail with stable machine-readable errors and no state change.
4. The coordinator freezes an auditable snapshot at the configured cutoff; racing or late submissions cannot silently enter the frozen run.
5. The optimizer consumes the snapshot/version identified by the run and cannot commit; independent validation rejects a result violating participant bounds or configured allocation priorities.
6. Essential demand, flexible-first curtailment, no-battery v0 scope, partial provider acceptance, uniform peer clearing price, separate utility tariff, and separate platform fee are represented and checked according to the approved policy.
7. Duplicate commands/retries return the original outcome; key reuse with a different body conflicts; replay does not duplicate commits or simulated settlement entries.
8. Concurrent commands yield one valid event order and at most one committed allocation per run; consumers can detect gaps and resynchronize from a snapshot/cursor.
9. Model output and inter-agent messages cannot bypass deterministic validation or produce real-world side effects; invalid model output is rejected and unavailable local inference does not silently fall back remotely.
10. Material unresolved issues create an auditable human escalation; only an authorized human can resolve it, and unresolved state is not represented as a committed decision.
11. Audit records link input snapshot, policy/config, optimizer/validator versions, approvals, committed allocation, and simulated settlement, while privacy controls restrict household-level data and secrets.
12. The configured local-model base URL, model ID, authentication, completion support, and egress behavior are explicit and independently verified before making any claim that inference or telemetry remains local.
