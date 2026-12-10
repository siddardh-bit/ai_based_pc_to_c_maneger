# Architecture index

This index maps the design work for the agent-mediated residential energy-marketplace simulation. It summarizes boundaries and links to the detailed documents; each linked spec distinguishes confirmed v0 decisions, proposed technical design, and unresolved questions.

## System at a glance

Participants and reviewers use the marketplace UI and authenticated API. The backend owns identity-scoped commands and authoritative state. A coordinator may request AI-generated forecasts or recommendations, but validates and records proposals before any state change. A deterministic backend domain function clears each frozen interval. Settlement and meter outputs are simulation records only. The UI and communication channels present committed state; they are not sources of truth.

```mermaid
flowchart LR
  UI[Marketplace UI] --> API[Backend API]
  API --> Domain[Domain and clearing]
  Domain --> State[(State, audit, simulated ledger)]
  Worker[Interval scheduler] --> Domain
  Coordinator[AI coordinator] --> API
  Coordinator --> Model[Configured model endpoint]
  Domain --> Events[Outbox and UI events]
  Events --> UI
  Comms[Agent communication] --> Coordinator
  Settlement[Simulated settlement] --> State
```

The model endpoint's internal routing is not verified. The diagram does not imply local-only inference or any real utility, grid, payment, or meter connection.

## Design documents

| Workstream | Document | Focus |
|---|---|---|
| AI coordination | [AI coordination](ai-coordination.md) | Agent roles, recommendation/forecast flow, coordinator authority, and human review. |
| Communication | [Agent communication](agent-communication.md) | Message contracts, delivery, correlation, retries, and trust boundaries. |
| Backend | [Backend architecture](backend-architecture.md) | Domain model, lifecycle, deterministic clearing, API, persistence, security, and operations. |
| Settlement | [Simulated settlement](simulated-settlement.md) | Peer allocations, fallback tariff, platform fee, simulated ledger, and reconciliation. |
| UI | [Marketplace UI](marketplace-ui.md) | Participant/reviewer flows and presentation of interval, decision, and settlement states. |

The AI coordination, communication, settlement, and UI documents are being updated on their dedicated branches. Their paths are agreed, but the files may not exist in this checkout until those branches are integrated and merged; broken links before integration are expected.

## Confirmed v0 decisions

- The product is a jurisdiction-neutral residential prosumer simulation using 15-minute delivery intervals (96 per day).
- There are no batteries or other storage in v0.
- Dispatch is cost-first; essential demand is protected ahead of flexible demand, which is curtailed first when supply is insufficient.
- Provider offers may be partially accepted. Accepted community sellers receive a uniform peer clearing price.
- Utility/grid fallback is a separate configurable tariff, and the platform fee is accounted for separately.
- Agents advise or forecast; validated backend logic owns writes and outcomes. Important changes may require human approval.
- There are no real payments, utility integrations, grid commands, or jurisdiction-specific rules in v0.

## Proposed cross-workstream contracts

- **Authority:** backend state and validated domain results are authoritative; agent messages, notifications, and UI stream events are not.
- **Trust:** agent/model content is untrusted data. Validate schema, ownership, current version, lifecycle state, and business constraints before writes.
- **Replayability:** interval inputs and configuration are frozen/versioned; processing and published events are idempotent and replayable.
- **Accounting:** peer clearing, fallback tariff, and platform-fee entries remain separate. The settlement spec must not imply real money movement.
- **Privacy:** model endpoint reachability is not proof of local-only inference. Do not send household data until the endpoint's routing and data policy are verified.

## Open decisions and integration status

The repository currently contains documentation only; there is no application stack or executable architecture. The backend spec is the detailed starting proposal. The following policy areas remain open and must be reconciled before implementation:

- peer clearing-price formula and allocation fairness/tie-breaking;
- how the configurable fallback tariff participates in cost-first dispatch and what happens when essential demand remains unmet;
- currency, rounding, and who pays the platform fee;
- human-approval thresholds and permissions;
- same-home generation/load netting, network losses, forecast freshness, and simulated meter behavior.

The user has also indicated that two additional inputs will follow. The AI coordination, communication, settlement, and UI docs are on their dedicated branches at the paths linked above and may not resolve from this checkout until those branches are integrated and merged. This index and the other design docs do not make open choices authoritative; product decisions and future tests remain the sources of truth.
