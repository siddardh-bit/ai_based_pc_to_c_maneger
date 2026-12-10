# Agent Communication Protocol

## Status and scope

This document records the current product decisions and proposes a v0 protocol for communication among residential prosumer agents, a coordinator, and deterministic marketplace components. It is a design proposal, not an implemented contract. It describes a simulation only: no real payments, trading, or grid commands.

The repository currently has no application code or existing interface definitions. Transport, persistence, authentication, and exact API shapes remain open implementation choices.

## Confirmed product decisions

| Area | Confirmed |
|---|---|
| Market context | Jurisdiction-neutral residential prosumer simulation |
| Delivery | 15-minute intervals, 96 intervals per day |
| Allocation priorities | Cost-first; protect essential demand; curtail flexible load first |
| Storage | No batteries in v0 |
| Community supply | Provider offers may be partially accepted; accepted peer supply is settled at one uniform clearing price |
| Other charges and supply | Utility fallback uses a separate configurable tariff; platform fee is separate |
| Agents and oversight | Each participant has an AI agent; a coordinator mediates, records debates and decisions, and escalates important decisions to a human |
| Model endpoint | User specified `http://localhost:20128/v1` for local model access |

These decisions do not determine jurisdiction-specific market rules, tariff values, units, or cutoff times.

## Protocol principles

1. Treat the coordinator as the authoritative broker and sequencer for each market run. Agents exchange typed proposals through it rather than directly changing shared state.
2. Keep the optimizer and policy validation deterministic. Language-model output can inform proposals but cannot commit allocations, settlement, payments, or grid actions.
3. Use explicit, versioned events for state changes. A chat message is not an authoritative market input or decision.
4. Bind every input and decision to a delivery interval and an immutable run snapshot. Late or revised data must follow an explicit policy.
5. Keep peer clearing price, utility fallback tariff, and platform fee as distinct values in allocations and simulated records.
6. Make all side-effecting handlers idempotent and auditable.

## Event envelope

Use a versioned typed JSON envelope. The following is illustrative; it is not a committed API schema:

```json
{
  "schema_version": "1",
  "event_id": "evt_...",
  "event_type": "ParticipantOfferSubmitted",
  "market_run_id": "run_...",
  "interval": {
    "start_utc": "2030-01-01T00:00:00Z",
    "end_utc": "2030-01-01T00:15:00Z",
    "timezone": "Etc/UTC"
  },
  "sender": {
    "principal_id": "participant_...",
    "role": "participant_agent"
  },
  "participant_id": "participant_...",
  "revision": 3,
  "occurred_at": "2030-01-01T00:01:00Z",
  "received_at": "2030-01-01T00:01:02Z",
  "correlation_id": "run_...",
  "causation_id": "evt_previous...",
  "idempotency_key": "run_...:participant_...:offer:3",
  "expires_at": "2030-01-01T00:05:00Z",
  "payload": {},
  "provenance": {
    "source": "participant_agent",
    "policy_version": "..."
  }
}
```

The payload must be typed per event. Validate schema version, authenticated principal, participant ownership, units and ranges, interval, revision, expiry, and policy constraints before accepting the event or passing it to another component. The server assigns `received_at`; clients cannot use it to backdate inputs. Avoid embedding free-form reasoning in authoritative fields.

Candidate event types include:

- `IntervalForecastSubmitted`
- `ParticipantIntentSubmitted` and `ParticipantOfferSubmitted`
- `MarketRoundOpened` and `InputSnapshotFrozen`
- `AllocationProposed` and `AllocationCommitted`
- `SimulatedSettlementRecorded`
- `HumanReviewRequested` and `HumanReviewResolved`

## Participants and authority boundaries

| Component | Proposed responsibility and boundary |
|---|---|
| Participant agent | Submit forecasts, needs, and offers only for its authenticated participant; provide non-binding analysis |
| Coordinator | Authenticate and authorize events; sequence the run; freeze inputs; record debate and decisions; initiate escalation; publish committed outcomes |
| Optimizer | Consume a frozen, validated snapshot and versioned policy; return a candidate allocation and price breakdown; cannot directly commit |
| Validator | Deterministically check optimizer output against schema, participant limits, essential-load protection, flexible-load priority, and configured policy |
| Settlement simulator | Consume committed allocations and interval-delivery outcomes; create simulation records only; no payment rail |
| UI and human reviewer | Read coordinator-owned state and submit explicitly authorized actions or decisions; cannot impersonate agents |
| Local model adapter | Return advisory text or structured proposals to an authorized caller; no direct access to commit, settlement, payment, or grid-control operations |

Use distinct service principals and least-privilege permissions. Authenticate senders and authorize each participant-scoped operation on the server; do not trust a participant ID supplied only in a payload. Agents must not be able to commit outcomes or alter another participant's data.

## Interval lifecycle and allocation

There are 96 delivery intervals in a day. A proposed v0 lifecycle is one configurable market round per delivery interval:

1. Open a run and accept interval-scoped forecasts, participant intents, and provider offers.
2. Close input at a configured cutoff before delivery and freeze a revisioned input snapshot.
3. Run the deterministic optimizer against the frozen snapshot and the versioned policy.
4. Validate the candidate allocation, record the complete decision inputs and outputs, then commit the outcome before the interval begins.
5. Record interval delivery in the simulator and produce a simulated settlement record.

The round cadence is a proposal; the exact cutoff and minimum lead time are open choices. A frozen run is immutable. A late submission must be rejected or assigned to a later run according to an explicit policy; it must not silently revise a committed allocation.

The optimizer should protect essential demand, curtail flexible load before essential demand, and allow partial acceptance of provider offers. Its output should report, separately, peer allocations and uniform clearing price, utility fallback quantity and configured tariff, and platform fee. Do not infer jurisdiction-specific rules or numerical defaults from this proposal. Battery dispatch is out of scope for v0.

## Idempotency, retries, and stale inputs

- Require a stable idempotency key for every command that can create or change state. Scope keys to market run, participant, command type, and revision as appropriate.
- Deduplicate in an inbox and return the original result for a duplicate request. Reusing a key with a different payload is a conflict, not a second operation.
- Persist accepted state changes and outbound events with a transactional inbox/outbox pattern where the chosen storage supports it.
- Retry transient failures with bounded backoff. After exhaustion, record an explicit failed/dead-letter state and alert or escalate; never report success-shaped fallback data.
- Bind forecasts and offers to an interval, revision, and expiry. Reject expired, unauthorized, malformed, or superseded revisions with a machine-readable reason.
- Once the input snapshot is frozen, preserve it for audit. Corrections should be represented as explicit new events and handled by a configured policy, not by editing historical input.
- Retries and replays must not duplicate allocations or simulated settlement records.

## Governance and escalation

Agent discussion is advisory, not a voting or consensus mechanism. The coordinator should time-box discussion, retain relevant proposals and reasons, and pass only validated structured inputs to the deterministic optimizer. The optimizer's result remains a proposal until validation succeeds and the coordinator commits it.

Escalate to a human when an issue is material under configured policy, including unresolved ambiguity, conflicting or invalid participant inputs, policy violations, or a run that cannot complete before its deadline. Record the trigger, context, requested decision, responder, and resolution. While unresolved, keep the run pending or use only an explicitly configured safe fallback. The escalation criteria, timeout behavior, and fallback are open choices; this document does not prescribe a market rule.

Treat prompts, participant messages, retrieved content, and model outputs as untrusted data. Apply deterministic parsing and validation before any state change. No agent or model should be able to invoke real trading, payment, or grid-control operations.

## Privacy and auditability

Keep an append-only event and decision history with event IDs, actor identity, timestamps, input snapshot reference, policy/configuration version, optimizer version, validation results, human decisions, and links between causes and outcomes. Preserve enough information to replay the simulation without treating generated rationale as ground truth.

Minimize household-level data in shared prompts and broad event payloads. Scope reads to the participant and role that need the information, separate private input from shared market summaries, and define retention, deletion, and redaction rules before production use. Avoid logging credentials, raw secrets, or unnecessary personal data. These retention and access policies remain to be decided.

## Local model boundary

The specified base URL is `http://localhost:20128/v1`. A read-only check of `GET /models` returned an OpenAI-shaped model catalog. This establishes endpoint reachability and catalog-response compatibility only; chat/completion compatibility, the selected model, authentication requirements, and inference locality were not verified.

Configure the base URL, model ID, and any authentication explicitly; do not assume an Ollama model name or that authentication is unnecessary. The adapter should accept only an approved loopback endpoint, avoid automatic remote fallback, and disable outbound telemetry where configurable. A loopback URL alone does not prove that the local service does not proxy inference or telemetry remotely. Confirm egress behavior independently before claiming that prompts remain on-device. Keep the model adapter replaceable and advisory-only.

## Open implementation choices

- Transport, event-store technology, and the public/internal API boundaries
- Authentication mechanism, principal provisioning, and participant-to-agent binding
- Canonical energy/currency units, numeric precision, timezone, and daylight-saving handling
- Auction cadence, cutoff and lead time, late-input handling, and run deadlines
- Essential/flexible classification ownership and validation rules
- Utility fallback configuration, fee accounting, and simulated-delivery inputs
- Human escalation thresholds, timeout, and safe fallback behavior
- Audit retention, data minimization, access, and redaction policy
- Local model ID and auth configuration, completion API support, and verified network egress
