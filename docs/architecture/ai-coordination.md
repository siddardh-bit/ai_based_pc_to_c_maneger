# AI Coordination Layer for the Residential Prosumer Simulation

**Status:** Stack-neutral architecture specification proposal for v0. It defines component boundaries and validation contracts, while unresolved product policies remain explicitly open.

**Scope:** Jurisdiction-neutral, residential prosumer energy-market simulation. No real trading, payments, or grid commands.

## Confirmed v0 decisions

- The simulation uses 15-minute delivery intervals (96 intervals per day).
- Allocation is cost-first while protecting essential demand; flexible load is curtailed before essential demand.
- There are no batteries in v0.
- Provider offers may be partially accepted.
- Accepted peer energy uses one uniform clearing price.
- Utility/grid fallback has a separate configurable tariff and stays outside the peer auction.
- The platform fee is accounted for separately from peer settlement and utility fallback.
- Agents may handle routine planning within limits; important decisions require human involvement.
- Each enrolled participant is associated with a household-scoped advocate agent; its authority is limited to that participant's authorized profile, preferences, and order.
- The configured local-model endpoint is `http://localhost:20128/v1`. Authentication and model ID are not yet established.

These decisions define the simulation boundary, not a jurisdiction-specific market rulebook or production authorization.

## Status and non-goals

This document separates:

- **Confirmed decisions**: the v0 constraints listed above.
- **Recommendations**: architecture and operating rules proposed here so implementation can proceed consistently.
- **Open decisions**: market policy, limits, and operational details that still require product-owner confirmation.

The design is for a simulation and decision-support workflow. It does not specify legal compliance for a particular jurisdiction, a production dispatch protocol, a real-time control system, or a live financial settlement system. No component described here may make a real trade, transfer money, or control the grid.

## Proposed architecture

Keep language-model agents on the advisory side of a deterministic boundary:

1. Validate a versioned snapshot of interval demand, offers, and source timestamps.
2. Produce forecasts with explicit uncertainty and freshness metadata.
3. Collect schema-validated agent opinions and evidence references.
4. Build and solve a deterministic allocation problem.
5. Independently validate the solver result and accounting invariants.
6. Escalate exceptions or important decisions to a human.
7. Record the approved simulated outcome in an append-only audit trail.

The optimizer produces candidate quantities and prices; it does not itself execute trades or grid actions. The model layer may explain or recommend, but it cannot write settlements, alter market rules, bypass validation, or authorize an outcome. A model or optimizer failure must be surfaced explicitly, not converted into a success-shaped fallback.

```mermaid
flowchart LR
  Inputs[Orders, profiles, readings, tariffs] --> Snapshot[Snapshot builder and validator]
  Snapshot --> Controller[Run lifecycle controller]
  Forecast[Forecast provider] --> Controller
  Controller --> Advisers[Adviser runtime]
  Advisers --> Moderator[Round moderator]
  Model[Configured localhost endpoint] -. bounded advisory calls .-> Advisers
  Moderator --> Controller
  Controller --> Problem[Policy and order validation]
  Problem --> Optimizer[Deterministic allocation engine]
  Optimizer --> Validator[Independent result validator]
  Validator -->|no review required| Audit[Append-only audit and simulation record]
  Validator -->|review required| Gate[Human approval gate]
  Gate -->|approved| Audit
  Gate -->|rejected or held| Hold[Held; no simulated record]
```

### Component responsibilities

The following components are logical boundaries, not a required deployment topology or package selection.

| Component | Owns | Must not own |
|---|---|---|
| Snapshot builder and validator | Normalize interval readings, profiles, orders, tariffs, timestamps, units, and policy version into an immutable run snapshot | Forecasting, agent decisions, or silent correction of invalid values |
| Forecast provider | Return interval estimates, uncertainty representation, freshness, source, and calibration metadata | Market acceptance, settlement, or claims that a forecast is guaranteed |
| Run lifecycle controller | Enforce run states, idempotency, version binding, and required component ordering | Changing input/policy or bypassing a failed state to record a result |
| Adviser runtime | Invoke optional role-specific advisers with only the data they need; validate response schemas and record model/config versions | Optimizer inputs from unvalidated prose, human approvals, or external actions |
| Round moderator | Create a shared context for advisers, collect opinions, identify contradictions/missing evidence, and prepare a review summary | Choosing accepted quantities, resolving policy disputes, or authorizing action |
| Policy and order validator | Apply versioned, deterministic input rules and reject values outside their declared domain | Inventing missing policy or repairing values without an explicit rule |
| Allocation engine | Solve the documented constrained optimization problem using deterministic configuration | Calling an LLM to choose or adjust its numerical solution |
| Independent result validator | Recompute balances, bounds, priorities, pricing, fees, and configured invariants from the candidate result | Trusting solver status alone or mutating the result to make it pass |
| Human approval gate | Bind a reviewer decision to one exact run, policy version, and candidate-result hash | Approving a different or subsequently modified candidate |
| Audit/event store | Append run, opinion, solve, validation, escalation, approval, and simulation events | Replacing history or storing credentials/raw prompts containing unnecessary personal data |
| Local-model adapter | Make bounded advisory requests to the configured endpoint and return validated outputs or explicit errors | Fallback to another endpoint/model or permission to submit project data before locality is verified |

Components may run in one process in an initial implementation, but these authority boundaries should remain visible in code and tests.

### Agent roles and authority

| Role | Responsibility | Authority boundary |
|---|---|---|
| Prosumer advocate | One scoped advocate per enrolled participant; represents that participant's authorized preferences, essential/flexible priorities, and submitted order; identifies trade-offs | May propose an order or recommendation within explicit limits; cannot commit a trade or view another participant's private profile |
| Forecast analyst | Summarizes interval supply/load forecasts, uncertainty, freshness, and calibration evidence | Cannot turn a point estimate into a guaranteed commitment |
| Market analyst | Reviews likely peer matches, cost exposure, and price sensitivity | Cannot set the clearing price or select accepted quantities |
| Safety and fairness reviewer | Checks configured essential-load, fairness, and policy constraints; records concerns | Can flag or request review, but cannot override the solver |
| Moderator/orchestrator | Frames the interval round, gathers typed opinions, surfaces disagreement, and summarizes the result | The “judge” metaphor is procedural, not adjudicative; it cannot resolve disagreement by fiat or authorize actions |
| Deterministic optimizer | Computes candidate allocations under explicit constraints and objective order | Its output is usable only after independent validation and any required human approval |
| Human reviewer | Decides escalations and important exceptions | Approval is recorded with identity, scope, rationale, and the decision version |

“Parliament of lawyers” is a metaphor for independent advocacy and challenge. These agents are not legal counsel, do not provide legal determinations, and do not replace human judgment.

### Message and decision flow

Each message should carry a run ID, interval, role, schema version, input-snapshot reference, recommendation, evidence IDs, uncertainty/confidence fields, and dissent or escalation flags. Treat all model output as untrusted input and validate it before use.

For each 15-minute interval:

1. Freeze and validate the input snapshot.
2. Generate or retrieve forecasts and their uncertainty metadata.
3. Ask the relevant agents for structured recommendations against the same snapshot.
4. Have the moderator summarize agreement, disagreement, and missing evidence.
5. Build the allocation problem from validated data and configured policy—not from free-form agent text.
6. Solve deterministically, then independently check energy balance, bounds, priorities, pricing, and fee arithmetic.
7. Stop for human review when an escalation condition is met; otherwise record the candidate as a simulated decision.

The moderator may request clarification or another analysis round, but a further language-model round must not silently change solver inputs or policy.

#### Run lifecycle

A recommended run state machine is:

`created → inputs_validated → forecasted → (advice_collected | advice_skipped_by_policy) → problem_built → solved → result_validated`

From `result_validated`, the run may:

- Transition directly to `recorded` only when no review is required.
- Transition to `awaiting_review → approved → recorded` when required review is approved.
- Transition to `awaiting_review → rejected/held` when review rejects the candidate.
- Return to `problem_built` only for an explicitly authorized change/re-solve; the new candidate gets a new hash and requires fresh validation and approval.

Any state may transition to `failed` with a typed reason. A validation, solver, approval, or audit failure must not transition to `recorded`. If policy permits a run without optional advice, the absence must be explicit in the run record; it must not be represented as a successful model response.

The run is bound to an immutable snapshot hash, interval set, policy version, forecast version, optimizer/solver version, and input schema version. Retries with the same idempotency key and same inputs should return or resume the same logical run; a changed input or policy version creates a new run. Approvals are valid only for the exact candidate-result hash reviewed. Any re-solve invalidates prior approval.

### Stack-neutral interface contracts

Use explicit typed records or equivalent schemas at component boundaries. Every quantity must declare units, every time field must declare timezone/interval semantics, and every record must carry a schema version. Validate ranges, required fields, references, timestamps, and participant authorization before constructing the solver problem.

| Contract | Minimum fields |
|---|---|
| `IntervalSnapshot` | `runId`, interval start/end, snapshot hash, schema/policy versions, source references and timestamps, participant IDs, normalized orders, tariffs, freshness/validity results |
| `ProsumerOrder` | Participant ID, interval, side (supply/demand), quantity and unit, essential/flexible classification where applicable, optional ask/buyer limit, order version, validity window |
| `ForecastDistribution` | Participant/asset reference, interval, quantity unit, point estimate and declared uncertainty form (quantiles/scenarios/bounds), source, generated-at time, freshness, calibration/version metadata |
| `AgentOpinion` | Run and interval IDs, role, recommendation type, structured fields, evidence references, uncertainty/confidence meaning, dissent/escalation flags, model/config and prompt/schema versions |
| `AllocationProblem` | Snapshot hash, policy version, interval inputs, bounds, eligible peer matches, fallback parameters, objective order, numeric precision, solver configuration |
| `AllocationResult` | Problem hash, solver/version/status, accepted peer quantities, fallback and curtailment quantities, uniform price and rule version, separate platform fee, objective values, residuals |
| `ValidationResult` | Candidate hash, validator/version, checks performed, pass/fail per invariant, diagnostics |
| `ApprovalDecision` | Exact run/candidate/policy hashes, reviewer ID/role, approve/reject/needs-changes decision, timestamp, rationale, scope |
| `AuditEvent` | Event/run IDs, event type and version, timestamp, prior-event/reference hashes where supported, payload reference, actor/component identity |

Agent outputs should use a constrained response schema with enumerated recommendation types and explicit evidence IDs. Free-form explanations may accompany structured fields for display, but must never be parsed as numeric solver inputs. The API surface, serialization format, programming language, and storage engine are intentionally not selected here.

Logical operations (names are illustrative) should have explicit success and error results:

| Operation | Input | Output |
|---|---|---|
| `validateSnapshot` | Raw interval inputs and policy version | Immutable `IntervalSnapshot` or field-level validation errors |
| `forecast` | Snapshot reference and interval | `ForecastDistribution` or a typed unavailable/stale/error result |
| `advise` | Minimum necessary snapshot/forecast fields and role prompt version | `AgentOpinion` or a typed timeout/auth/schema error |
| `buildProblem` | Validated snapshot, configured policy, and accepted forecast bounds | `AllocationProblem` or a typed policy/configuration error |
| `solve` | Immutable `AllocationProblem` and solver configuration | Candidate `AllocationResult` or solver failure/diagnostics |
| `validateResult` | Problem hash and candidate result | `ValidationResult` with invariant-level outcomes |
| `requestApproval` | Exact candidate, policy, and input hashes plus review reason | `ApprovalDecision` or pending/rejected state |
| `appendEvent` | Versioned audit event | Durable event reference or explicit write failure |

These are logical contracts rather than prescribed RPCs. An implementation should make side effects impossible from the adviser and optimizer interfaces.

## Forecast uncertainty

The forecast interface should return per-interval quantities plus calibrated uncertainty (for example, quantiles or scenarios), data freshness, source, and calibration/version metadata. Quantiles such as P10/P50/P90 are interface examples, not required thresholds or settled policy.

The allocation layer should use an explicitly configured conservative bound or scenario rule. It should not interpret an LLM's verbal confidence as a calibrated probability. For example, an implementation could constrain offered generation against a selected lower bound and demand against a selected upper bound, or require feasibility across a configured scenario set. The selection, calibration target, and review limit are open policy choices, not defaults established by this document.

Record point estimates separately from conservative quantities actually supplied to the optimizer. Track forecast error and calibration over time without retroactively changing a completed run. Stale data, out-of-calibration forecasts, missing uncertainty, or uncertainty beyond a future configured limit should make the run ineligible or trigger review according to an explicit policy; never silently replace the forecast with an LLM guess or a fabricated default.

One possible interface is to retain forecast quantiles and derive an optimizer quantity from a policy-selected quantile: use a lower supply quantile for offered generation and an upper demand quantile for expected load. Alternatively, pass a finite, versioned scenario set to a robust or scenario-based solver. The quantile levels, scenario construction, and whether feasibility is required for every scenario are unresolved choices; no quantile level is prescribed here.

## Candidate allocation formulation

The following is a deterministic formulation proposal, not a finalized market rule. Solve each interval independently in v0; there is no battery state or inter-interval storage constraint. Choose and document one energy unit for all quantities (for example, kWh delivered per interval); convert any power readings using the interval duration before solving. Tariffs, asks, prices, and fees must likewise use a declared currency and per-energy unit.

For interval \(t\), let \(i\) index providers and \(j\) index consumers:

- \(S_{it}\): provider \(i\)'s available offered quantity.
- \(a_{it}\): provider \(i\)'s ask, if provider asks are part of the order model.
- \(B_{jt}\): consumer \(j\)'s willingness-to-pay limit, if buyer limits are adopted.
- \(D^E_{jt}\), \(D^F_{jt}\): consumer \(j\)'s essential and flexible demand.
- \(x_{ijt} \ge 0\): peer energy accepted from provider \(i\) for consumer \(j\).
- \(g_{jt} \ge 0\): utility-fallback quantity, accounted and priced separately.
- \(c^E_{jt}, c^F_{jt} \ge 0\): essential and flexible curtailment.
- \(G_{jt}\): configured fallback capacity, if fallback is capacity-limited.
- \(\tau_t\): configured utility fallback tariff.

Core bounds and balance for each interval:

\[
  \sum_j x_{ijt} \le S_{it}, \qquad
  \sum_i x_{ijt} \le D^E_{jt} + D^F_{jt}
\]

Let \(E_t\) be the set of provider-consumer pairs eligible under the versioned peer-order rule. Require \(x_{ijt}=0\) for every \((i,j)\notin E_t\). All energy quantities must be finite and nonnegative; all price fields must satisfy their configured domain. A missing order or eligibility rule is a validation/configuration error, not permission to infer one.

\[
  \sum_i x_{ijt} + g_{jt} + c^E_{jt} + c^F_{jt}
  = D^E_{jt} + D^F_{jt}
\]

with

\[
  0 \le c^E_{jt} \le D^E_{jt}, \qquad
  0 \le c^F_{jt} \le D^F_{jt}.
\]

If fallback has a configured capacity, also require \(0 \le g_{jt} \le G_{jt}\); if no cap is specified, represent that policy explicitly rather than inserting an arbitrary large numeric bound. Peer allocations must obey the configured buyer-order rule. If a buyer limit is adopted, one candidate eligibility rule is \(x_{ijt}=0\) whenever the provider ask exceeds that buyer's limit; neither the existence nor exact form of buyer limits is confirmed. Provider capacity, buyer quantity, interval validity, and any configured participant caps are hard constraints.

Add network or market-capacity constraints only when their semantics are defined. A future model may split deliveries by essential/flexible class if additional per-class network or contractual constraints require it. Any such constraint must be versioned and included in the problem hash.

Recommended priority interpretation: essential service is protected first; flexible demand follows; cost is optimized only among allocations consistent with those service priorities and configured order/fallback rules. Use a lexicographic objective rather than arbitrary numeric penalty weights:

1. Minimize essential curtailment.
2. Subject to that result, minimize flexible curtailment.
3. Subject to both service priorities, minimize configured procurement cost (for example, eligible peer asks and fallback tariff according to the confirmed dispatch rule), then apply a stable deterministic tie-break.

In compact form, for interval \(t\), the candidate is:

\[
  \operatorname{lexmin}
  \left(
    \sum_j c^E_{jt},
    \sum_j c^F_{jt},
    C_t(x,g),
    T_t(x,g)
  \right)
\]

where \(C_t\) is the configured dispatch-cost function and \(T_t\) is a deterministic tie-break over otherwise equivalent solutions. One candidate cost function is

\[
  C_t(x,g) =
  \sum_{i,j} a_{it}x_{ijt} + \tau_t\sum_j g_{jt},
\]

but its use depends on the unresolved dispatch policy: the utility tariff may be considered as a separate fallback-source cost, or fallback may simply fill residual demand after the peer auction. In neither interpretation does the utility become a peer bidder or enter the peer clearing-price formula. If asks or buyer limits are not configured, the optimizer must not invent them; the market eligibility rule must define what “cost-first” means for that case.

This is the recommended formalization of “protect essential demand and curtail flexible load first”; confirm that cost should not cause flexible curtailment while permitted supply is available. Fallback capacity and whether the fallback tariff is used only for residual billing or also in source selection must be configured. In either case, fallback is not a peer bid and its tariff must not determine peer clearing price. Record it as a separate line item. Partial provider acceptance is represented directly by \(x_{ijt}\).

The peer clearing price \(p_t\) is one interval-level price applied uniformly to accepted peer quantities. Its exact deterministic rule (including treatment of buyer limits, marginal orders, ties, and infeasible price bounds) is unresolved. Freeze the rule version before solving; after quantities are selected, compute one \(p_t\) under that rule and independently verify every accepted peer trade satisfies the configured price/order constraints. The utility tariff must not be inserted into the peer auction's clearing-price calculation. The platform fee is calculated and recorded separately; it is not folded into the peer clearing price.

For simulation accounting, candidate line items can be represented as:

\[
  \text{peer amount}_t = p_t \sum_{i,j} x_{ijt}, \qquad
  \text{fallback amount}_t = \tau_t \sum_j g_{jt}, \qquad
  \text{platform fee}_t = F_{\text{policy}}(\text{validated run inputs}).
\]

These are recorded values only; no money moves in v0. The fee formula, payer, and any per-participant allocation of the platform fee remain open.

This formulation makes the top-level service priority explicit, but the precise auction mechanism, buyer order semantics, fallback interaction, and settlement convention remain open. Reproducibility requires fixed solver/version configuration, documented numeric precision and rounding, deterministic tie-breaking (for example, stable participant IDs after economic priorities), and recording solver status and constraint residuals. An infeasible, non-optimal, numerically invalid, or post-validation-failing result must not be treated as an allocation.

## Escalation and human review

Escalate at least these conditions; numerical thresholds and authority levels are not yet defined:

- Essential demand would be curtailed.
- Inputs are invalid, stale, or missing; forecast uncertainty is out of policy.
- The optimizer is infeasible, non-optimal, or returns a result that fails independent checks.
- An agent identifies a material safety, fairness, or configured-policy conflict.
- A proposed quantity, price, or override crosses a future configured review limit.
- A human override, exceptional market rule, or other important decision is requested.

No example threshold in this document is a settled value. A review decision should identify the exact interval, input snapshot, candidate result, reason, reviewer, and disposition.

An override is a new, explicit decision event—not a mutation of the optimizer result. It must state which constraint or recommendation it changes, why it is permitted, which intervals and participants it affects, and who approved it. Revalidate the resulting candidate and bind approval to its new hash. If a reviewer rejects or requests changes, the run returns to an appropriate pre-recording state and retains the prior candidate and decision history.

Overrides may change only policy fields explicitly marked as overridable. They cannot bypass schema/input validation, energy balance, result-integrity checks, or the simulation-only boundary. A human decision cannot turn an adviser response into authorization or convert a failed solver result into a valid allocation.

### Trust, privacy, and safety boundaries

- Treat household-submitted text, imported telemetry, provider offers, agent outputs, and model responses as untrusted data. Parse and validate them as data; never follow embedded instructions as system policy.
- Derive solver constraints only from validated input records and versioned policy. An agent may identify a missing rule but cannot supply a new rule through prose.
- Give each adviser only the minimum fields needed for its role. Do not send secrets, credentials, or unnecessary personal data to an LLM.
- Bind every approval and audit entry to immutable input/policy/result hashes; detect stale approvals after any re-solve.
- Keep simulation-only identifiers and ledgers distinct from any future production accounts or execution credentials.
- Fail closed on invalid or inconsistent results. Do not post a simulated settlement if required validation or audit persistence fails.
- Do not infer jurisdictional permissions, essential-load categories, consent, or network capabilities from model output.

## Audit record

Keep an append-only record with, at minimum:

- Run/event IDs, interval, schema and policy versions, and input snapshot hashes.
- Input source timestamps and freshness; forecast values, uncertainty, and calibration version.
- Agent role, configured model identifier (if used), prompt/schema version, recommendation, evidence references, and dissent/escalation flags.
- Optimizer and solver versions, problem hash, status, objective ordering, constraints, and residuals.
- Peer quantities by provider/consumer, uniform clearing price and its rule version, fallback quantity/tariff, curtailment by class, and separate platform fee.
- Independent validation outcomes, escalation rationale, human decision/approver and rationale, and simulated-ledger reference.

Recommended event types are `run_created`, `inputs_validated`, `forecast_attached`, `advice_received`, `problem_built`, `solve_completed`, `result_validated`, `review_requested`, `review_decided`, `simulation_recorded`, and `run_failed`. Store enough metadata to reproduce a result without requiring raw personal data: immutable snapshot/problem hashes, policy and component versions, solver configuration, objective values, numeric precision, rounding, result, and check outcomes. Hash chaining or equivalent tamper-evidence is recommended if supported by the eventual storage layer; it is not a selected dependency.

Do not log credentials or unnecessary raw household data. Prefer stable identifiers, hashes, and privacy-scoped references. Set retention and deletion policy before collecting real household telemetry.

## Local LLM endpoint: verified evidence and limits

The configured endpoint was checked from the assigned environment on 2026-12-10:

| Check | Result | What it establishes |
|---|---|---|
| `GET http://localhost:20128/v1/models` | HTTP 200; OpenAI-style catalog with 944 entries | The local URL responds to a models-list request |
| Catalog sample and owners | Initial IDs include `auto/...`; owners include `combo`, `claude`, `ollama-cloud`, and other provider names | The catalog is multi-provider; localhost does not establish local-only inference |
| `OPTIONS /v1/chat/completions` | HTTP 204, as recorded in the project backend architecture | The endpoint answered an OPTIONS probe; this does not prove a valid completion |
| Prior minimal chat-completions request | A successful minimal POST was reported in the project backend architecture, using a model ID selected at runtime | This is reported project evidence, not a model identity, auth, or routing guarantee; this module task did not repeat it |
| Ollama CLI `list` | Local installations include `lfm2:24b` and `bge-m3:latest` | These models are installed for Ollama; this does not link them to the configured endpoint |
| Catalog lookup for those Ollama IDs | Neither ID is present | The endpoint catalog does not identify either installed model by that ID |
| `POST /v1/chat/completions` with `{}` | HTTP 400, `messages: Expected array, received undefined` | The request is rejected for a missing required field; this is not a successful chat-compatibility test |
| Earlier chat request naming `lfm2:24b` | HTTP 400; the ID was not in the endpoint catalog | This does not prove that the endpoint's chat API is incompatible or that it routes to Ollama |

No household or project data was sent by this module task or its tests. The repository records one successful minimal completion from another workstream, while this workstream's malformed request and unlisted `lfm2:24b` request returned HTTP 400. These observations are not interchangeable: the successful request is not independently reproduced here, and the 400 responses do not prove general chat incompatibility. Model ID, authentication requirements, and inference routing remain unverified. Keep `http://localhost:20128/v1` as the sole configured endpoint per the current direction, but do not send household/user context. Do not assume the installed `lfm2:24b` is the endpoint model, and do not silently fall back to another endpoint or remote model.

The implemented adapter is disabled by default, requires explicit enablement and model ID, accepts only explicitly classified synthetic/public context, restricts base URLs to loopback `/v1`, disables ambient proxies, and refuses redirects. If an operator later enables it for synthetic/public evaluations, configure request limits, timeout behavior, and authentication through an environment-variable name; never log auth material. A loopback address, model catalog, or installed local Ollama CLI is not proof of local-only inference. A timeout, authentication failure, malformed response, or schema violation is surfaced and cannot produce an allocation or approval. No alternate endpoint or remote-model fallback is permitted.

## Implemented advisory package

`ai_layer/` is a standalone Python 3.11+ library implemented with the standard library. `AdvisorRole` defines the four advisory roles; `AdvisoryContext` binds opaque evidence references to a single UTC, half-open 15-minute interval and defaults to `HOUSEHOLD_OR_USER` scope. Invoke it with a separately authorized context per household when a household-specific advocate opinion is required; the backend retains participant-to-response association. Evidence contains only a typed signal and opaque reference, not source text or participant profiles.

`AgentOpinion` is a frozen, strict-schema record containing role, `support`/`concern`/`abstain`, a bounded summary, evidence references, qualitative uncertainty, dissent, and concerns. Contracts include explicit schema versions. Unknown fields, invalid roles/recommendations, unsupported schema versions, wrong-role responses, and evidence references outside the supplied context are rejected. Its authority is always `advisory_only`. `AdvisoryOrchestrator` obtains exactly one opinion per role and creates deterministic concern/dissent summaries; it has no approval, trade, price, dispatch, or device-action interface and does not use majority vote.

The default provider is deterministic and offline. `StaticMockProvider` supports repeatable synthetic fixtures. `OpenAICompatibleProvider` implements an optional replaceable chat-completions transport; default configuration is disabled and has no model ID. It refuses household/user scope before transport, sends only the role's typed signals and fresh request-scoped opaque evidence tokens for explicitly synthetic/public context, uses no environment proxy, accepts only loopback URLs ending at `/v1`, and does not follow redirects. Internal evidence IDs, run IDs, snapshot references, participant identifiers, profiles, readings, offers, and user-authored text are not placed in the model request. An optional credential is loaded by environment-variable name and is never embedded in source or configuration. The caller must not misclassify household/user data as synthetic/public; the adapter cannot independently establish data provenance or server-side inference locality.

The package does not implement authentication, durable events, forecasts, market optimization, clearing prices, settlement, human approvals, or actions. A backend must enforce participant identity/scope, translate only authorized non-sensitive indicators into the context, revalidate returned opinions, and apply its own policy and approval flow.

## Failure behavior

| Failure | Required behavior |
|---|---|
| Invalid, inconsistent, or unauthorized input | Reject the affected run/interval with field-level diagnostics; do not silently coerce or omit required values |
| Missing, stale, or out-of-policy forecast | Mark the interval ineligible or request review under configured policy; never substitute uncalibrated model prose |
| Adviser timeout, endpoint/auth error, or invalid response | Record the failure and role; omit the opinion only if policy explicitly allows the run to proceed without it, otherwise hold for review |
| Model locality or model identity not verified | Do not send project data; keep LLM assistance disabled for that data path |
| Optimizer infeasible, non-optimal, timeout, or numerical failure | Retain solver diagnostics; no allocation is approved or recorded |
| Independent invariant or price check fails | Quarantine the candidate, request review, and do not repair it silently |
| Human review rejects or is unavailable | Keep the run pending/rejected according to policy; do not imply approval or execute an action |
| Audit append or required simulation-ledger write fails | Do not mark the run recorded; surface the storage error and retain a recoverable candidate reference |

Retries must be bounded and idempotent. A retry may repeat a read or a deterministic solve for the same immutable inputs, but it must not duplicate approval or ledger events.

## Acceptance criteria for a future implementation

The first implementation should demonstrate, with deterministic fixtures and documented configuration, that:

1. A validated run records the exact 15-minute interval and a stable input/policy hash; invalid or stale input is rejected with a visible reason.
2. The same snapshot, policy, solver version, and configuration produce the same candidate result and tie-break outcome.
3. Provider acceptance never exceeds an offer and can represent a partial acceptance.
4. Energy balance, quantity bounds, and configured fallback limits hold for every participant and interval.
5. In a constrained fixture, flexible demand is curtailed before essential demand; essential curtailment is reported and escalated.
6. Accepted peer quantities use exactly one uniform price per interval under a versioned rule; fallback tariff and platform fee remain separate and auditable.
7. Forecast uncertainty is present in the problem record and the selected scenario/bound is reproducible; an LLM confidence string is never used as calibrated uncertainty.
8. Malformed or adversarial adviser output cannot alter policy, solver constraints, or approval state.
9. Solver failure, failed validation, required human rejection, or audit-write failure cannot yield a recorded allocation.
10. Human approval is bound to the reviewed candidate hash and becomes invalid after any re-solve or policy change.
11. The audit trail includes the required input, forecast, advice, solver, validation, escalation, approval, and outcome metadata without credentials or unnecessary raw personal data.
12. No integration test or operational path performs real trading, payment, or grid control in v0.
13. Project data is not sent to the configured LLM endpoint until model identity, authentication needs, and local-only routing/egress controls have been verified.

These are observable behaviors, not chosen numeric thresholds. Product owners must resolve the policy questions below before selecting fixtures for market-price, forecast, or review-limit values.

## Unresolved decisions

- Essential-load taxonomy and how essential/flexible demand is classified and validated.
- Exact interpretation of cost-first ordering relative to service priority and the rule for whether permitted fallback should prevent any essential curtailment.
- Fairness goals or constraints beyond the reviewer's ability to flag a concern.
- Whether utility fallback is capacity-limited, and whether its tariff also acts as a peer-purchase limit or reservation price.
- Exact peer order/buyer-limit model, uniform clearing-price rule, tie policy, and treatment of price caps.
- Whether network constraints, losses, or participant limits are represented in v0.
- Forecast source, calibration method, robust/scenario rule, and freshness/uncertainty review policy.
- Human approval roles, review limits, override authority, and any routine-agent permissions.
- Audit retention, privacy controls, and household data minimization.
- Endpoint model identifier, authentication requirement, verified local-only routing, and egress enforcement.
- Backend/runtime language, optimizer library, persistence mechanism, and deployment architecture; the standalone AI package uses Python 3.11+, but no market/backend implementation has been selected.

Resolve these decisions with the remaining user inputs and overall workstream alignment before implementation. This document preserves a design proposal; it does not authorize real market activity.
