# ai_based_pc_to_c_maneger

An agent-mediated residential prosumer energy-marketplace simulation. The project is currently at the documentation and design stage.

## Purpose

Explore how households with demand and generation can coordinate energy offers and simulated allocations through AI-assisted forecasts and recommendations, a deterministic market coordinator, and a clear audit trail. The backend remains the authority for market state and outcomes; agents are advisors, not independent trading actors.

## Confirmed v0 scope

- Simulate residential prosumers exchanging energy in 15-minute delivery intervals (96 intervals per 24-hour day).
- Use cost-first dispatch, prioritizing essential demand and curtailing flexible demand first when supply is insufficient.
- Permit partial acceptance of provider offers.
- Apply a uniform clearing price to accepted community sellers.
- Keep utility/grid fallback at a separate configurable tariff and keep the platform fee separate.
- Use AI agents for recommendations and forecasts, with a coordinating process that mediates and records decisions. Important changes may require human approval.
- Do not model batteries or other storage in v0.

These are product decisions. Technical designs linked below distinguish them from proposed implementation details and open policy questions.

## Non-goals and safety boundary

This version is a simulation only. It does not execute real trades, send grid commands, integrate with a utility, take payments, or apply jurisdiction-specific tariff, tax, consumer-protection, or market rules. Simulated readings are not physical meter data, and simulated settlement entries are not payable balances.

All agent/model output is untrusted input. Validate it against a schema, caller authorization, current resource version, lifecycle state, and business constraints before any write. Agents cannot directly clear a market or alter authoritative state. Human approval requirements must be explicit; no approval thresholds are implied by this README.

## Conceptual architecture

The diagram is a design proposal, not a description of code already present.

```mermaid
flowchart LR
  Person[Participant or reviewer] --> UI[Marketplace UI]
  UI --> API[Authenticated API]
  API --> App[Application services]
  App --> Domain[Deterministic domain functions]
  Domain --> DB[(Transactional state and audit)]
  Scheduler[Durable interval worker] --> App
  App --> Outbox[(Transactional outbox)]
  Outbox --> UI
  App --> Coordinator[Agent coordinator]
  Coordinator --> Model[Configured model endpoint]
  Tariff[Configured fallback tariff] --> Domain
  Domain -. simulated ledger only .-> DB
```

In the proposed flow, the API validates commands, the domain layer computes deterministic outcomes from frozen interval inputs, and persistence commits the result before events are published. The model endpoint supplies recommendations or forecasts only; the fallback tariff is configuration for the simulation, not a utility connection.

## Interval workflow

1. Open a 15-minute interval and accept validated demand plans, generation forecasts, and provider offers.
2. At the configured cutoff, freeze the inputs and configuration versions.
3. Run deterministic cost-first community allocation, protecting essential demand ahead of flexible demand. Record partial offer acceptance, flexible curtailment, fallback supply, and any unmet essential demand distinctly.
4. Publish the immutable result and audit event.
5. Generate simulated readings and non-payable settlement entries from the committed allocations. Do not send payments or commands to external infrastructure.

The clearing-price formula, equal-price fairness/tie-breaking, fallback-vs-community price ordering, and several accounting policies remain open; see the backend design.

## Architecture documentation

| Area | Document | Status |
|---|---|---|
| System overview and cross-area navigation | [Architecture index](docs/architecture/README.md) | This branch |
| Backend, domain model, API, persistence, and operations | [Backend architecture](docs/architecture/backend-architecture.md) | This branch |
| AI coordination and decision boundaries | [AI coordination](docs/architecture/ai-coordination.md) | Dedicated branch |
| Agent-to-agent communication | [Agent communication](docs/architecture/agent-communication.md) | Dedicated branch |
| Simulated allocation and settlement | [Simulated settlement](docs/architecture/simulated-settlement.md) | Dedicated branch |
| User flows and marketplace UI | [Marketplace UI](docs/architecture/marketplace-ui.md) | Dedicated branch |

The four dedicated-branch documents may not yet be present in this checkout. Their links are expected to resolve after the workstreams are integrated and merged.

## Local model endpoint

The specified endpoint is `http://localhost:20128/v1`. At the time of the assigned-environment check (2026-12-10), `GET /v1/models` returned an OpenAI-style list with 944 entries and `OPTIONS /v1/chat/completions` returned `204`. The fresh probe sent no prompt. A prior minimal chat-completions request was recorded as successful, but none of these observations proves that the endpoint cannot proxy to a remote model service or establishes its general authentication requirements.

Do not hardcode a model ID or assume local-only egress. Keep the base URL, selected model ID, and any required authentication configurable for the backend runtime. Verify the service's routing/network behavior before sending household data. A loopback URL is relative to the backend process/container, not necessarily to the browser or host machine.

## Development status

This repository contains design documentation only; there is no application implementation, test suite, dependency manifest, or selected language/framework/database yet. The architecture documents are proposals for review, not evidence that APIs or services exist. No build or test command is available at this stage.

The system-level index links the coordinated workstreams and highlights their integration status. Open product and policy decisions should be settled before implementation; do not infer them from the proposed API or data model.
