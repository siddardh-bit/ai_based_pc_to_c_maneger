# AI Coordination Layer for the Residential Prosumer Simulation

**Status:** Design proposal for v0; not an implementation specification.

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
- The configured local-model endpoint is `http://localhost:20128/v1`. Authentication and model ID are not yet established.

These decisions define the simulation boundary, not a jurisdiction-specific market rulebook or production authorization.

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

### Agent roles and authority

| Role | Responsibility | Authority boundary |
|---|---|---|
| Prosumer advocate | Represents a household's configured preferences, essential/flexible priorities, and submitted order; identifies trade-offs | May propose an order or recommendation within explicit limits; cannot commit a trade |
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

## Forecast uncertainty

The forecast interface should return per-interval quantities plus calibrated uncertainty (for example, quantiles or scenarios), data freshness, source, and calibration/version metadata. Quantiles such as P10/P50/P90 are interface examples, not required thresholds or settled policy.

The allocation layer should use an explicitly configured conservative bound or scenario rule. It should not interpret an LLM's verbal confidence as a calibrated probability. Stale data, out-of-calibration forecasts, or uncertainty beyond a future configured limit should widen the feasible uncertainty set or trigger review; the exact rule and limit remain unresolved.

## Candidate allocation formulation

The following is a deterministic formulation proposal, not a finalized market rule. Solve each interval independently in v0; there is no battery state or inter-interval storage constraint.

For interval \(t\), let \(i\) index providers and \(j\) index consumers:

- \(S_{it}\): provider \(i\)'s available offered quantity.
- \(a_{it}\): provider \(i\)'s ask, if provider asks are part of the order model.
- \(D^E_{jt}\), \(D^F_{jt}\): consumer \(j\)'s essential and flexible demand.
- \(x_{ijt} \ge 0\): peer energy accepted from provider \(i\) for consumer \(j\).
- \(g_{jt} \ge 0\): utility-fallback quantity, accounted and priced separately.
- \(c^E_{jt}, c^F_{jt} \ge 0\): essential and flexible curtailment.

Core bounds and balance:

\[
  \sum_j x_{ijt} \le S_{it}, \qquad
  \sum_i x_{ijt} \le D^E_{jt} + D^F_{jt}
\]

\[
  \sum_i x_{ijt} + g_{jt} + c^E_{jt} + c^F_{jt}
  = D^E_{jt} + D^F_{jt}
\]

with

\[
  0 \le c^E_{jt} \le D^E_{jt}, \qquad
  0 \le c^F_{jt} \le D^F_{jt}.
\]

Add any network or market-capacity limits only when their semantics are defined. A future model may split source deliveries by essential/flexible class if required to enforce additional per-class constraints.

Use a lexicographic objective rather than arbitrary numeric penalty weights:

1. Minimize essential curtailment.
2. Subject to that result, minimize flexible curtailment.
3. Subject to both service priorities, minimize the configured procurement cost and apply a stable deterministic tie-break.

This objective order expresses “protect essential demand and curtail flexible load first.” Fallback capacity and its role in the cost comparison must be configured; the fallback tariff remains outside peer price formation and is recorded as a separate line item. Partial provider acceptance is represented directly by \(x_{ijt}\).

The peer clearing price \(p_t\) is one interval-level price applied uniformly to accepted peer quantities. Its exact deterministic rule (for example, a marginal accepted order rule, including treatment of buyer limits and ties) is unresolved. The utility tariff must not be inserted into the peer auction's clearing-price calculation. The platform fee is calculated and recorded separately; it is not folded into the peer clearing price.

Reproducibility requires fixed solver/version configuration, documented numeric precision, deterministic tie-breaking (for example, stable participant IDs after economic priorities), and recording solver status and constraint residuals. An infeasible, non-optimal, or post-validation-failing result must not be treated as an allocation.

## Escalation and human review

Escalate at least these conditions; numerical thresholds and authority levels are not yet defined:

- Essential demand would be curtailed.
- Inputs are invalid, stale, or missing; forecast uncertainty is out of policy.
- The optimizer is infeasible, non-optimal, or returns a result that fails independent checks.
- An agent identifies a material safety, fairness, or configured-policy conflict.
- A proposed quantity, price, or override crosses a future configured review limit.
- A human override, exceptional market rule, or other important decision is requested.

No example threshold in this document is a settled value. A review decision should identify the exact interval, input snapshot, candidate result, reason, reviewer, and disposition.

## Audit record

Keep an append-only record with, at minimum:

- Run/event IDs, interval, schema and policy versions, and input snapshot hashes.
- Input source timestamps and freshness; forecast values, uncertainty, and calibration version.
- Agent role, configured model identifier (if used), prompt/schema version, recommendation, evidence references, and dissent/escalation flags.
- Optimizer and solver versions, problem hash, status, objective ordering, constraints, and residuals.
- Peer quantities by provider/consumer, uniform clearing price and its rule version, fallback quantity/tariff, curtailment by class, and separate platform fee.
- Independent validation outcomes, escalation rationale, human decision/approver and rationale, and simulated-ledger reference.

Do not log credentials or unnecessary raw household data. Prefer stable identifiers, hashes, and privacy-scoped references.

## Local LLM endpoint: verified evidence and limits

The configured endpoint was checked from the assigned environment on 2026-12-10:

| Check | Result | What it establishes |
|---|---|---|
| `GET http://localhost:20128/v1/models` | HTTP 200; OpenAI-style catalog with 944 entries | The local URL responds to a models-list request |
| Catalog sample and owners | Initial IDs include `auto/...`; owners include `combo`, `claude`, `ollama-cloud`, and other provider names | The catalog is multi-provider; localhost does not establish local-only inference |
| Ollama CLI `list` | Local installations include `lfm2:24b` and `bge-m3:latest` | These models are installed for Ollama; this does not link them to the configured endpoint |
| Catalog lookup for those Ollama IDs | Neither ID is present | The endpoint catalog does not identify either installed model by that ID |
| `POST /v1/chat/completions` with `{}` | HTTP 400, `messages: Expected array, received undefined` | The request is rejected for a missing required field; this is not a successful chat-compatibility test |
| Earlier chat request naming `lfm2:24b` | HTTP 400; the ID was not in the endpoint catalog | This does not prove that the endpoint's chat API is incompatible or that it routes to Ollama |

No valid completion was run and no project data was sent. The model ID, authentication requirements, chat behavior, and inference routing remain unverified. Keep `http://localhost:20128/v1` as the sole configured endpoint per the current direction, but do not send project context until the selected model ID and local-only route are verified and outbound routing is demonstrably controlled. Do not assume the installed `lfm2:24b` is the endpoint model, and do not silently fall back to another endpoint or remote model.

If a later approved integration uses this endpoint, place it behind a narrow adapter that accepts only the configured model ID and typed advisory tasks. A timeout, authentication failure, malformed response, or schema violation should be surfaced and should not produce an allocation or approval.

## Unresolved decisions

- Essential-load taxonomy and how essential/flexible demand is classified and validated.
- Whether utility fallback is capacity-limited, and whether its tariff also acts as a peer-purchase limit or reservation price.
- Exact peer order/buyer-limit model, uniform clearing-price rule, tie policy, and treatment of price caps.
- Whether network constraints, losses, or participant limits are represented in v0.
- Forecast source, calibration method, robust/scenario rule, and freshness/uncertainty review policy.
- Human approval roles, review limits, override authority, and any routine-agent permissions.
- Audit retention, privacy controls, and household data minimization.
- Endpoint model identifier, authentication requirement, verified local-only routing, and egress enforcement.
- Application language, optimizer library, persistence mechanism, and deployment architecture; the current repository contains no implementation from which to select these.

Resolve these decisions with the remaining user inputs and overall workstream alignment before implementation. This document preserves a design proposal; it does not authorize real market activity.
