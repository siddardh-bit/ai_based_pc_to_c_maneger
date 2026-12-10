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

## Product goals and non-goals

### Goals

- Let a household understand and edit its simulated prosumer profile, offers, and requirements.
- Make the status of each 15-minute round and the basis of its simulated outcome legible.
- Show the complete modeled disposition of demand: peer fills, unmet demand, protected essential demand, flexible-load curtailment, and utility fallback.
- Make agent recommendations, coordinator decisions, escalations, and human actions attributable and reviewable.
- Keep the experience usable with assistive technology, on narrow screens, and when data is missing or uncertain.

### Non-goals for v0

- Executing a real energy trade, payment, utility enrollment, device control, or grid dispatch.
- Representing batteries or battery dispatch.
- Treating a forecast or agent recommendation as a guaranteed outcome.
- Defining jurisdiction-specific compliance, tariffs, currency, settlement rules, or a production backend API.

## Audience and proposed personas

These are UX roles to validate, not finalized account types or authorization rules.

| Persona | Primary need | Typical tasks |
|---|---|---|
| Household prosumer | Understand and manage both production and consumption in the simulation | Review home inputs, create an offer, create a requirement, inspect interval results |
| Household buyer | Understand whether demand was met and at what modeled cost | Set requirements, designate load priorities, inspect peer fills and utility fallback |
| Household provider | Understand how an offer was allocated | Set offer quantity and price, see split fills and unfilled quantity |
| Coordinator / facilitator | Keep the discussion and decision record coherent; escalate important decisions | Review agent activity, record decisions, request or record human intervention |
| Observer / evaluator | Understand the simulation without changing its inputs | Follow a round, compare assumptions and outcomes, inspect explanations |

Buyer and provider describe activities, not mutually exclusive identities. Whether coordinator, observer, and household roles map to separate permissions is an open product decision.

## Experience principles

1. **Simulation is unmistakable.** Users should never have to infer whether an action affects a real energy service.
2. **Explain before asking for trust.** Show assumptions, data age, interval boundaries, constraints, and cost components where decisions are made.
3. **Protect and explain priorities.** Keep essential demand visibly protected and show flexible curtailment as an explicit modeled outcome.
4. **Separate proposal from decision.** Agent suggestions, coordinator records, human decisions, and calculated outcomes are different event types.
5. **Graceful degradation.** Missing forecasts or activity history should not be disguised as zero, current, or successful data.
6. **Same facts across views.** Dashboard, match detail, activity log, and settlement should reference the same interval and result identifiers.

## Proposed information architecture

The following screens and organization are recommendations for discussion; they are not confirmed product requirements.

1. **Household setup** — Configure a household that may act as a buyer, provider, or both. Enter or review simulated consumption and solar inputs, timezone, and household loads classified as essential or flexible.
2. **Marketplace overview** — Summarize the next 15-minute interval, forecast freshness and uncertainty, current offer and requirement status, and the auction's current stage.
3. **Offers and requirements** — Provide distinct create/edit flows for energy offers and buyer requirements. Show interval, quantity, ask or price limit, status, and any split-offer behavior. Keep the two flows available to the same household.
4. **Auction timeline** — Present the progression from preparation and offer cutoff through matching, review, and simulated settlement. Clearly label each stage as simulated.
5. **Match and settlement detail** — Explain fills and costs per interval, including partial fills, unmet demand, curtailment, utility fallback, and platform fee.
6. **Agent activity and decisions** — Show the attributed discussion, coordinator-recorded decisions, escalations, and any human approval or override.

### Proposed navigation and page frame

- **Overview:** next interval, round status, forecast summary, open household tasks, and recent decisions.
- **Household:** profile, consumption and solar inputs, and essential/flexible load definitions.
- **Marketplace:** current and past offers and requirements, with a way to create either intent.
- **Rounds:** forecast, lifecycle timeline, simulated match results, and settlement details for a selected interval or round.
- **Activity:** agent discussion, coordinator records, escalations, and human decisions.
- **Settings / help:** simulation configuration and plain-language explanation of the simulation boundary, if these controls are in scope.

Persistent context should identify the selected household (where applicable), selected interval or round, and simulation status. The exact navigation pattern (tabs, side navigation, or another layout), route scheme, and household switching behavior remain open.

## Proposed primary flow

1. **Set up a household.** Explain the simulation before collecting inputs. Let a participant review or enter household consumption, solar production, and load priorities. Identify input source and last-updated time where available.
2. **Create a market intent.** A provider drafts an offer; a buyer drafts a requirement. A household may do both. Summarize the affected 15-minute intervals and any price or quantity assumptions before submission to the simulation.
3. **Review the interval and forecast.** Show the interval's expected supply and demand, forecast range, source, timestamp, and assumptions. Mark stale or unavailable information plainly.
4. **Follow the auction.** Display whether the simulated round is preparing, open, at cutoff, matching, awaiting review, or settled. Avoid implying that a real-world transaction or dispatch is occurring.
5. **Inspect the result.** Show each partial fill and its explanation. Keep peer clearing price, utility fallback tariff, platform fee, and estimated simulated total as separate line items.
6. **Review or override.** Present the coordinator's proposed decision, affected interval and loads, and modeled consequences. Require an explicit human action where configured; provide a clear cancel path.
7. **Read the simulated settlement.** Summarize matched peer energy, any unmet demand, flexible-load curtailment, utility fallback, fees, and assumptions without presenting the result as a bill or payment due.

### Detailed proposed user flows

#### Household setup and profile update

1. Show the simulation notice and explain what household information is used for.
2. Let the participant select buyer, provider, or both as activities; do not make those activities exclusive.
3. Collect or review consumption and solar-production inputs, with units, interval coverage, source, and last-updated time. Do not silently fill missing values with zero.
4. Let the participant identify household loads and mark each as essential or flexible. Explain how each priority affects the simulation.
5. Review the profile as a summary before saving. Distinguish saved inputs from inferred or forecast values.
6. On update, show which subsequent simulated rounds may use the revised profile. Whether historical rounds are recalculated is an open question.

#### Create or edit an offer

1. Choose one or more eligible 15-minute intervals and enter a quantity and unit.
2. Enter an asking price if the simulation requires one; explain that it is an input to matching, not a payment or guaranteed sale price.
3. Indicate whether the offer may be split across multiple matches when this behavior is available.
4. Review the offer, intervals, assumptions, and simulation-only notice.
5. Save as a draft or submit to the simulated round according to the agreed lifecycle. Provide a clear edit/cancel path before cutoff; after cutoff, explain which changes are no longer available.

#### Create or edit a buyer requirement

1. Select the 15-minute intervals and enter required quantity and unit.
2. Set a maximum peer price if supported by the matching policy.
3. Associate demand with essential or flexible loads, using the household's reviewed priority definitions.
4. Review how essential protection, flexible curtailment, peer matching, and utility fallback are modeled.
5. Save or submit to the simulated round. Explain the effect of changes after the round cutoff rather than implying edits were applied.

#### Review, approve, or override a result

1. Open a result with its round and interval context.
2. Read the match explanation and inspect individual fill slices, unmet demand, curtailment, and cost lines.
3. If an action requires human review, show the proposal source, decision owner, deadline if any, affected households/loads/intervals, and modeled consequences.
4. Offer explicit approve, override, or cancel/defer actions only if those actions are defined by the product. An override must capture the chosen alternative and a reason if the policy requires one.
5. Confirm the recorded action and show whether it changes only the simulation record or triggers another modeled calculation. Never imply a real-world command.

#### Inspect activity and history

1. Filter or select a round and interval.
2. Read a chronological event list; distinguish each agent's advocacy from coordinator records and human actions.
3. Open an event to inspect its evidence references and uncertainty where available.
4. Navigate from an event to the affected offer, requirement, match, or decision without losing the selected interval context.
5. Show when history is unavailable, incomplete, or filtered; do not present a partial log as complete.

## Screen content and interaction requirements

| Screen | Required content | Primary interactions |
|---|---|---|
| Overview | Simulation banner; household and interval context; round stage; forecast source/freshness/range; draft or review tasks | Select interval/round; continue setup; open a draft or result |
| Household profile | Buyer/provider activities; consumption and solar input summaries; units, source and freshness; load priority list | Edit profile; add/edit a load; review before save |
| Offers / requirements | Draft and active intents by interval; quantity/unit; price input where applicable; lifecycle status; split-fill indicator | Create, edit, cancel when allowed; inspect cutoff and review summary |
| Round timeline | Current stage, relevant timestamps, pending work, unavailable/failed state if applicable | Open stage details; navigate to forecast, intents, results, or activity |
| Forecast detail | Interval, supply/demand estimates, range, assumptions, source, generated time and freshness | Compare intervals where supported; read non-chart summary |
| Match detail | Fill slices and rationale; peer clearing price; unmet quantity; priority/curtailment outcome; separate fallback and fee lines | Expand explanation; inspect linked offer/requirement; proceed to review if required |
| Approval / override | Proposal origin; decision requested; affected intervals and loads; modeled consequences; simulation notice | Approve, choose an override, cancel or defer where supported |
| Simulated settlement | Peer energy and price; utility fallback and tariff; platform fee; estimated total; assumptions and unresolved quantity | Expand line items; view source result; return to activity/history |
| Activity log | Attributed event type, actor, time, round/interval, evidence and uncertainty where available | Filter, expand details, navigate to affected object |

Content may be combined or split into pages as the implementation evolves, but the distinctions and decision-relevant information should remain.

## Round lifecycle and state model

The following user-facing labels are proposals; actual transitions and timing must come from the backend contract:

`Preparing` → `Open` → `Cutoff` → `Matching` → `Review` (when required) → `Simulated settlement` → `Complete`

Additional visible states should include `Draft`, `Cancelled`, `Unavailable`, and `Failed` where applicable. A status label should always be accompanied by explanatory text when the next action or outcome is not obvious. The UI must not infer that a round advanced simply because time passed locally; use an authoritative state and last-updated timestamp.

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

### Cost presentation

Keep the following amounts and quantities separate and label units and interval:

1. **Peer energy:** matched quantity and the uniform peer clearing price used by the simulation.
2. **Utility fallback:** residual quantity and configured utility tariff, separately modeled.
3. **Platform fee:** separate amount and basis, if defined.
4. **Estimated simulated total:** derived summary with a visible explanation of included and excluded components.

Do not invent a currency, fee formula, taxes, or utility tariff. If a component is unknown, show “not available” or “not configured” and avoid a total that implies completeness.

## Agent activity and human oversight

Use an attributable, chronological activity log. Each event should distinguish:

- **Agent contribution:** speaker or participant role, timestamp, recommendation or claim, and supporting evidence references when available.
- **Coordinator record:** the decision recorded, rationale, and any escalation.
- **Human action:** approval, override, or cancellation, including actor and timestamp where available.

Keep recommendations visually and semantically distinct from recorded decisions and outcomes. When confidence or uncertainty is available, show its basis, range, assumptions, and data freshness rather than a standalone score. For an approval or override, summarize the affected intervals and loads plus the modeled consequences before the person confirms. Do not imply that approval sends a command to a device, grid, utility, or payment system.

### Approval and override interaction states

- **Not required:** explain that the result is informational and no approval action is pending.
- **Pending:** identify what decision is requested, who can decide, affected intervals/loads, and any agreed deadline.
- **Submitting:** prevent accidental duplicate activation and indicate that the record is being saved.
- **Recorded:** show the decision, actor, time, and whether a new simulation result is expected.
- **Rejected or unavailable:** retain the proposed action and explain that no decision was recorded.
- **Overridden:** preserve the original recommendation and append the override as a distinct, attributable event; never erase the audit trail.

Authorization and the conditions requiring approval are not yet defined. Until they are, these interaction states are design guidance only, not a permission model.

## Simulation-only language

Use persistent, direct wording throughout the experience, for example:

> **SIMULATION — No energy is bought or sold. No payment or grid/device command is sent.**

Repeat the notice in context on offer/requirement review, match approval, and settlement screens. Label forecasts, prices, quantities, and totals as simulated or estimated where appropriate. Avoid live-market language that could be mistaken for an actual order, a real bill, a payment due, or grid dispatch.

### Real-world boundary

The interface is an informational simulation. A user action may create or change a simulated profile, intent, review decision, or result only as defined by the application. No control should imply or initiate a real purchase/sale, payment, utility enrollment, device command, or grid dispatch. This boundary must be reflected in action labels, confirmation copy, status messages, and any exported or printable summary.

The model endpoint is backend-only context. The browser should not call `http://localhost:20128/v1` directly or present that address as a user-facing configuration. The backend/API integration approach is outside this UI spec.

## Accessibility and responsive behavior

- Use semantic headings, form labels, descriptions, and table headers; provide a logical reading order.
- Ensure all inputs, dialogs, timeline controls, and approval actions work by keyboard and expose visible focus.
- Announce meaningful auction-stage and result updates to assistive technology without repeatedly interrupting users.
- Do not encode essential/flexible priorities, match status, or uncertainty through color alone; pair color with text and, where useful, icons.
- Provide readable text summaries for charts and other visual forecast displays.
- Keep content usable at zoom and narrow viewport widths; allow tables and interval details to reflow or scroll without hiding essential information.
- State units, interval boundaries, timezone, data source, and freshness alongside the relevant values.

### Proposed accessibility target and responsive rules

Target WCAG 2.2 Level AA for the implemented experience, subject to product confirmation. In particular:

- Dialogs, menus, filters, and approval flows must have predictable focus entry, focus order, Escape/cancel behavior where appropriate, and focus return.
- Form errors must be associated with fields, described in text, and summarized when a submission fails.
- Dynamic lifecycle and result updates should use restrained status announcements; do not move focus unexpectedly.
- Tables must have programmatic headers and a usable narrow-screen alternative. Horizontal scrolling must not hide the meaning of a value.
- Do not use motion as the sole status cue; respect reduced-motion preferences if transitions are used.
- Controls should be large and separated enough for touch use, with the exact target-size implementation validated during UI work.

## Loading, empty, stale, and error states

Every data-backed screen should distinguish “no data”, “not loaded yet”, “unavailable”, and “failed”; none should look like a successful zero-valued result.

| Condition | Recommended behavior |
|---|---|
| Initial loading | Show a labeled progress state and preserve the screen's context; avoid placeholder numbers that look real |
| No household profile | Explain which setup step is needed and provide a clear path to create/review a profile |
| No offers or requirements | Explain that none exist for the selected interval; provide an appropriate draft action |
| No forecast | State that forecast data is unavailable, show its source/status if known, and avoid estimating silently |
| No matches | Distinguish a valid zero-fill result from missing/failed matching; show unmet quantity and fallback only if actually returned |
| No activity events | Say no events are recorded for this filter/round, including active filters |
| Stale data | Show last-updated time and a stale label; explain whether it affects the result or requires review |
| Partial response | Identify which sections are incomplete and do not calculate a misleading total from missing components |
| Request failure | Describe what failed in user language, preserve entered drafts where safe, and offer retry when retry is supported |
| Save/approval failure | Confirm that no action was recorded; keep the user’s selection and avoid a success-shaped fallback |
| Permission denied | Explain that the action is unavailable to this user and how to proceed, without exposing sensitive data |
| Unknown status | Show an explicit unrecognized/unavailable state and last update; do not guess the next stage |

Retry behavior, offline support, and data retention after failure need product/API decisions. Do not retry non-idempotent actions in a way that could create duplicate simulated intents or decisions.

## Suggested interface data boundaries

These are conceptual UI data shapes to guide later API alignment, not agreed schemas or transport details:

- **Common metadata:** stable identifier, relevant household/round/interval references, status, created/updated time, and revision/version where needed for stale-write detection.
- **Household profile:** household identity, participant activities, timezone, simulated consumption and solar inputs with unit/source/freshness, and loads with `essential` or `flexible` priority.
- **Load:** stable identifier, label, priority, quantity/unit, and the intervals to which it applies. Whether essential demand can ever be explicitly edited or overridden remains a policy decision.
- **Offer:** household, interval(s), quantity/unit, asking price/currency if applicable, split-fill allowance, and lifecycle status.
- **Requirement:** household, interval(s), quantity/unit, maximum peer price/currency if applicable, and load priority/curtailment association.
- **Forecast:** interval, supply/demand estimates and units, range or uncertainty, source, generated time, freshness, and assumptions.
- **Auction round:** stable identifier, interval set, authoritative stage, relevant cutoff/transition timestamps, and last-updated time.
- **Match result:** round and interval, fill slices, peer clearing price/currency, unmet demand, essential/flexible disposition, utility fallback quantity/tariff, separate platform fee, estimated simulated total, explanation, assumptions, and completeness status.
- **Fill slice:** offer and requirement references, quantity/unit, peer clearing price, and any partial-fill remainder reference.
- **Activity event:** event identifier, actor/role, timestamp, event type (contribution, recommendation, recorded decision, escalation, or human action), content, evidence references, uncertainty, and linked object references.
- **Review decision:** proposed action, affected intervals and loads, modeled consequence, available choices, decision status, actor/time, and reason where supported.

Represent unavailable values explicitly rather than substituting zero or an empty string. Include units and timezone for interval-based values. Keep currency, tariff, and fee semantics configurable only after the domain rules are agreed. These shapes are discussion boundaries, not a mandate to adopt a specific API or storage design.

The UI should depend on a backend contract chosen for the application; the local model endpoint is not itself a frontend contract.

## Privacy and data handling principles

These principles are proposed for product and backend review:

- Collect only household information needed for the simulation and disclose its purpose at entry.
- Make the source and freshness of profile data visible; let participants correct their own inputs where permitted.
- Avoid placing household-level details in public marketplace views or agent messages unless required and explicitly approved by product policy.
- Attribute agent and human activity while avoiding unnecessary personal information in the audit display.
- Use clear retention/deletion expectations for household inputs and activity history; these are not yet defined.
- Do not expose credentials, local model endpoint configuration, or sensitive backend diagnostics in the UI.
- Treat model output as untrusted content: render it as text, distinguish evidence from generated claims, and provide a route to flag or review questionable content.

Data access, sharing between participants, retention, and export behavior require explicit product and backend decisions before implementation.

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
- What should household participants be able to see about other households, and which details must remain private?
- What are the retention, deletion, export, and audit-history rules?
- Which user roles can create intents, record coordinator decisions, or approve/override outcomes?
- How should the UI handle simultaneous edits and stale revisions?
- Is WCAG 2.2 AA the accepted accessibility target?

Until these questions are decided, treat the proposed navigation, lifecycle labels, interaction details, and conceptual data shapes as discussion material rather than settled behavior.

## Proposed acceptance criteria

These criteria make the design reviewable; they are not claims about existing application behavior.

### Product behavior

- A household can be represented as both buyer and provider without creating contradictory persona assumptions.
- A user can review household inputs and distinguish saved, inferred, missing, and stale values.
- Offers and requirements are presented against explicit 15-minute interval boundaries and units.
- A valid result visibly distinguishes partial peer fills, unmet quantity, essential-demand protection, flexible-demand curtailment, utility fallback, and platform fee.
- Peer clearing price is not presented as the utility tariff; the simulated total states which components are included.
- An unavailable or failed calculation cannot be mistaken for a valid zero-fill or successful settlement.

### Oversight and safety

- Agent recommendations, coordinator records, human decisions, and calculated outcomes have distinct labels and attribution.
- Approval or override review states the affected intervals/loads and modeled consequences before confirmation.
- Overriding a recommendation preserves the recommendation and appends a separate decision event.
- No UI text or control suggests that the simulation sends a real trade, payment, utility enrollment, device command, or grid dispatch.
- The local model endpoint is not used as a direct browser integration or surfaced as a user setting.

### Accessibility and clarity

- Primary flows are operable by keyboard, expose visible focus, and have labeled controls and actionable error text.
- Status and priority remain understandable without color; important dynamic updates are announced without unexpected focus changes.
- Narrow-screen and zoomed layouts preserve access to interval, unit, cost, status, and action information.
- Forecast and match charts, if used, have equivalent text summaries.
- A user can identify the selected household, interval/timezone, data freshness, and simulation status from relevant screens.

Final acceptance requires agreement on the open policy/API questions and testing against the chosen accessibility target.
