# Residential energy marketplace simulation

An agent-mediated residential prosumer energy-marketplace simulation. The first runnable backend MVP accepts one interval of demand, provider offers, and optional simulated grid fallback, then returns a deterministic allocation.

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

The diagram is the target architecture proposal, not a description of the current deployment. The MVP implements only the stateless API and deterministic clearing slice; persistence, scheduling, agent coordination, and event delivery are future work.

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

## Implemented MVP workflow

1. Submit one UTC-aligned 15-minute interval with buyer demand, peer offers, fallback configuration, and a platform fee.
2. The API validates the complete request and deterministically allocates peer offers in cost order, serving essential demand before flexible demand.
3. Optional fallback fills residual demand after peer supply, subject to its configured cap. The response reports peer and fallback lines, unmet essential demand, curtailed flexible demand, and simulated costs.

The service is stateless: it does not open or schedule intervals, persist results, generate meter readings, or settle balances.

## Target interval workflow

1. Open a 15-minute interval and accept validated demand plans, generation forecasts, and provider offers.
2. At the configured cutoff, freeze the inputs and configuration versions.
3. Run deterministic cost-first community allocation, protecting essential demand ahead of flexible demand. Record partial offer acceptance, flexible curtailment, fallback supply, and any unmet essential demand distinctly.
4. Publish the immutable result and audit event.
5. Generate simulated readings and non-payable settlement entries from the committed allocations. Do not send payments or commands to external infrastructure.

The MVP uses the highest accepted peer ask as the uniform peer clearing price; equal-price ordering is deterministic by IDs but is not a fairness policy. Fallback runs after peer supply and is kept out of the peer price. The platform fee is applied to peer-allocated energy only. Further policy questions are listed in the backend design.

## Architecture documentation

| Area | Document | Status |
|---|---|---|
| System overview and cross-area navigation | [Architecture index](docs/architecture/README.md) | Integrated design |
| Backend, domain model, API, persistence, and operations | [Backend architecture](docs/architecture/backend-architecture.md) | MVP + target design |
| Simulation request/response contract | [Simulation API v1](docs/api/simulation-v1.md) | Implemented |
| AI coordination and decision boundaries | [AI coordination](docs/architecture/ai-coordination.md) | Design |
| Agent-to-agent communication | [Agent communication](docs/architecture/agent-communication.md) | Design |
| Simulated allocation and settlement | [Simulated settlement](docs/architecture/simulated-settlement.md) | Design |
| User flows and marketplace UI | [Marketplace UI](docs/architecture/marketplace-ui.md) | Design |

The architecture documents describe planned system areas; the presence of a design document does not imply the corresponding service is implemented.

## Local model endpoint

The specified endpoint is `http://localhost:20128/v1`. At the time of the assigned-environment check (2026-12-10), `GET /v1/models` returned an OpenAI-style list with 944 entries and `OPTIONS /v1/chat/completions` returned `204`. The fresh probe sent no prompt. A prior minimal chat-completions request was recorded as successful, but none of these observations proves that the endpoint cannot proxy to a remote model service or establishes its general authentication requirements.

Do not hardcode a model ID or assume local-only egress. Keep the base URL, selected model ID, and any required authentication configurable for the backend runtime. Verify the service's routing/network behavior before sending household data. A loopback URL is relative to the backend process/container, not necessarily to the browser or host machine.

## Development status

The backend MVP is implemented with Python 3.11+ and FastAPI under `backend/`. It has no database, authentication, agent/model calls, scheduler, real utility/grid/payment integration, or device control. The API is intended for local simulation and is not production-ready.

From the repository root in PowerShell:

```powershell
python -m venv backend\.venv
backend\.venv\Scripts\Activate.ps1
python -m pip install -e "backend[dev]"
python -m uvicorn app.main:app --app-dir backend --reload
```

In another terminal, run the focused tests with `python -m pytest backend\tests -q`. The development server binds to loopback by default; keep it local because authentication and production deployment controls are not implemented.

The local model endpoint is not called by this MVP. Open product/policy decisions and future architecture proposals are documented separately; do not infer implemented behavior from target designs.
