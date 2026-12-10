# Residential Peer-Energy Marketplace UI

## Purpose and scope

This document describes a proposed user experience for a jurisdiction-neutral, residential prosumer energy-market simulation. It is a design reference, not an implementation specification or a promise of real-world energy services.

The interface should make each simulated interval understandable: what a household offered or requested, how the matching result was reached, what remains unmet, and what the modeled cost includes. It should also make agent recommendations and human decisions distinguishable and reviewable.

## Confirmed product decisions

These are established requirements, not UI proposals:

- The initial product is a simulation, not a live energy market.
- Residential households can both produce and consume energy.
- Trading and demand are modeled in 15-minute delivery intervals.
- Batteries are out of scope for v0.
- Matching is cost-first. Essential demand is protected; flexible demand is curtailed first.
- Community offers may be split across multiple matches.
- Matched peer energy uses a uniform peer clearing price.
- Utility fallback is shown separately at its configured tariff; the platform fee is also separate.
- Agents advocate for individual participants in an open marketplace discussion. A coordinator records decisions and escalates important ones for human intervention.

The local model endpoint `http://localhost:20128/v1` is backend-only context. It does not define a browser integration or the UI's API contract.

## Proposed information architecture

The following screens and organization are recommendations for discussion; they are not confirmed product requirements.

1. **Household setup** — Configure a household that may act as a buyer, provider, or both. Enter or review simulated consumption and solar inputs, timezone, and household loads classified as essential or flexible.
2. **Marketplace overview** — Summarize the next 15-minute interval, forecast freshness and uncertainty, current offer and requirement status, and the auction's current stage.
3. **Offers and requirements** — Provide distinct create/edit flows for energy offers and buyer requirements. Show interval, quantity, ask or price limit, status, and any split-offer behavior. Keep the two flows available to the same household.
4. **Auction timeline** — Present the progression from preparation and offer cutoff through matching, review, and simulated settlement. Clearly label each stage as simulated.
5. **Match and settlement detail** — Explain fills and costs per interval, including partial fills, unmet demand, curtailment, utility fallback, and platform fee.
6. **Agent activity and decisions** — Show the attributed discussion, coordinator-recorded decisions, escalations, and any human approval or override.

## Proposed primary flow

1. **Set up a household.** Explain the simulation before collecting inputs. Let a participant review or enter household consumption, solar production, and load priorities. Identify input source and last-updated time where available.
2. **Create a market intent.** A provider drafts an offer; a buyer drafts a requirement. A household may do both. Summarize the affected 15-minute intervals and any price or quantity assumptions before submission to the simulation.
3. **Review the interval and forecast.** Show the interval's expected supply and demand, forecast range, source, timestamp, and assumptions. Mark stale or unavailable information plainly.
4. **Follow the auction.** Display whether the simulated round is preparing, open, at cutoff, matching, awaiting review, or settled. Avoid implying that a real-world transaction or dispatch is occurring.
5. **Inspect the result.** Show each partial fill and its explanation. Keep peer clearing price, utility fallback tariff, platform fee, and estimated simulated total as separate line items.
6. **Review or override.** Present the coordinator's proposed decision, affected interval and loads, and modeled consequences. Require an explicit human action where configured; provide a clear cancel path.
7. **Read the simulated settlement.** Summarize matched peer energy, any unmet demand, flexible-load curtailment, utility fallback, fees, and assumptions without presenting the result as a bill or payment due.

## Match explanation and result breakdown

For each 15-minute interval, the result view should make it possible to answer:

- Which offers and requirements were matched, and in what quantities?
- Were offers split, and what remains unfilled or unmet?
- What was the uniform peer clearing price?
- How did the cost-first policy protect essential demand and curtail flexible demand?
- What quantity used utility fallback, and what configured tariff was applied?
- What platform fee was modeled?
- What is the estimated simulated total, and which assumptions affect it?

Show the match rationale in plain language, including the relevant price/order and constraints. A fill explanation should not suggest that the clearing price also applies to utility fallback. Keep all monetary amounts and forecast-dependent totals marked as estimates.

## Agent activity and human oversight

Use an attributable, chronological activity log. Each event should distinguish:

- **Agent contribution:** speaker or participant role, timestamp, recommendation or claim, and supporting evidence references when available.
- **Coordinator record:** the decision recorded, rationale, and any escalation.
- **Human action:** approval, override, or cancellation, including actor and timestamp where available.

Keep recommendations visually and semantically distinct from recorded decisions and outcomes. When confidence or uncertainty is available, show its basis, range, assumptions, and data freshness rather than a standalone score. For an approval or override, summarize the affected intervals and loads plus the modeled consequences before the person confirms. Do not imply that approval sends a command to a device, grid, utility, or payment system.

## Simulation-only language

Use persistent, direct wording throughout the experience, for example:

> **SIMULATION — No energy is bought or sold. No payment or grid/device command is sent.**

Repeat the notice in context on offer/requirement review, match approval, and settlement screens. Label forecasts, prices, quantities, and totals as simulated or estimated where appropriate. Avoid live-market language that could be mistaken for an actual order, a real bill, a payment due, or grid dispatch.

## Accessibility and responsive behavior

- Use semantic headings, form labels, descriptions, and table headers; provide a logical reading order.
- Ensure all inputs, dialogs, timeline controls, and approval actions work by keyboard and expose visible focus.
- Announce meaningful auction-stage and result updates to assistive technology without repeatedly interrupting users.
- Do not encode essential/flexible priorities, match status, or uncertainty through color alone; pair color with text and, where useful, icons.
- Provide readable text summaries for charts and other visual forecast displays.
- Keep content usable at zoom and narrow viewport widths; allow tables and interval details to reflow or scroll without hiding essential information.
- State units, interval boundaries, timezone, data source, and freshness alongside the relevant values.

## Suggested interface data boundaries

These are conceptual UI data shapes to guide later API alignment, not agreed schemas or transport details:

- **Household profile:** household identity, participant roles, timezone, simulated consumption and solar inputs with source/freshness, and loads with `essential` or `flexible` priority.
- **Offer / requirement:** household, interval, quantity and unit, applicable price, and lifecycle status; offers can indicate whether partial fills are permitted.
- **Forecast:** interval, supply/demand estimates, range or uncertainty, source, generation time, and assumptions.
- **Match result:** interval, fill slices, peer clearing price, unmet demand, utility fallback quantity and tariff, separate platform fee, estimated simulated total, and explanation.
- **Activity event:** actor or role, timestamp, event type (contribution, recommendation, recorded decision, escalation, or human action), evidence references, and uncertainty where available.
- **Review decision:** proposed action, affected intervals and loads, modeled consequence, decision, and actor/time where available.

The UI should depend on a backend contract chosen for the application; the local model endpoint is not itself a frontend contract.

## Open assumptions and questions

Resolve these before treating the proposals as final or implementing against a backend:

- Which units, currency, locale, and timezone presentation should the simulation use?
- Are household inputs and forecasts manual, synthetic, imported, or mixed? What provenance and update behavior should be shown?
- What are the exact auction cutoff, tie-break, matching, and split-fill rules beyond the confirmed product decisions?
- How is the configured utility fallback tariff selected and explained?
- What conditions require coordinator escalation or human approval, and who may override a result?
- What persistence and privacy expectations apply to household-level inputs and agent discussion?
- Which uncertainty estimates can be supported by the simulation and explained defensibly?
- Which devices and viewport sizes should receive priority?

Until these questions are decided, treat the proposed navigation, lifecycle labels, interaction details, and conceptual data shapes as discussion material rather than settled behavior.
