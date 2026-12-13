# AI Layer

A small, standard-library-only Python package for collecting **advisory opinions** around one residential-energy interval. It is not a market-clearing engine, backend, agent runtime, approval service, or action executor.

## Requirements and tests

- Python 3.11 or newer.
- No third-party dependencies or package installation are required.
- From the repository root, run:

```powershell
py -3 -m unittest discover -s ai_layer/tests -v
```

Tests use synthetic contexts and fake transports. They do not make network requests or contact the configured endpoint.

## What the module provides

- Four typed roles: `HOUSEHOLD_ADVOCATE`, `FORECAST_ANALYST`, `MARKET_ANALYST`, and `SAFETY_REVIEWER`.
- Frozen contracts for 15-minute UTC contexts, evidence references, qualitative uncertainty, structured opinions, and summaries.
- `RuleBasedProvider`, a deterministic offline provider, and `StaticMockProvider` for prebuilt offline opinions.
- `OpenAICompatibleProvider`, an optional chat-completions adapter. It is disabled by default.
- `AdvisoryOrchestrator`, which gathers one validated opinion per role and generates a deterministic summary of concerns and dissent.

An opinion can recommend `support`, `concern`, or `abstain`; it cannot represent approval or an action. Its evidence references must be drawn from the supplied context. The orchestrator does not decide a trade, price, dispatch, device command, or human approval, and its result exposes `authority == "advisory_only"`.

## Offline example

Contexts intentionally contain opaque evidence references and typed signals rather than participant profiles, meter readings, free-form prompts, prices, or quantities. The default scope is `HOUSEHOLD_OR_USER`; local providers can process it, but the optional model adapter refuses it.

```python
from datetime import datetime, timedelta, timezone

from ai_layer import (
    AdvisoryContext,
    AdvisoryOrchestrator,
    AdvisorySignal,
    EvidenceReference,
)

start = datetime(2026, 12, 10, 9, 0, tzinfo=timezone.utc)
context = AdvisoryContext(
    run_id="synthetic-run",
    interval_start=start,
    interval_end=start + timedelta(minutes=15),
    snapshot_ref="synthetic-snapshot",
    evidence=(
        EvidenceReference("synthetic-evidence-1", AdvisorySignal.FORECAST_UNCERTAIN),
        EvidenceReference("synthetic-evidence-2", AdvisorySignal.ESSENTIAL_LOAD_AT_RISK),
    ),
)

summary = AdvisoryOrchestrator().summarize(context)
print(summary.summary_text)
assert summary.authority == "advisory_only"
assert not summary.authorizes_trade
assert not summary.authorizes_grid_or_device_action
```

The rule-based provider reports configured signals and evidence IDs. It does not estimate calibrated probabilities or infer facts absent from the context. The qualitative uncertainty field is explicitly not a probability.

For household-specific advice, the backend invokes the orchestrator with a separate authorized context for each household and keeps the response-to-participant association itself. The package does not accept a participant identifier or use one as authority.

## Provider configuration and privacy boundary

The configured base URL defaults to `http://localhost:20128/v1`, but the provider makes **no network request by default**. Enabling it requires both `enabled=True` and an explicit model ID. It accepts only `DataScope.SYNTHETIC_OR_PUBLIC` contexts; the normal household/user scope is rejected before transport. The request contains only the requested role, that role's typed signals, and fresh request-scoped opaque evidence tokens. Internal evidence IDs, run IDs, snapshot references, participant identifiers, profiles, readings, offers, and user-authored text are omitted.

The adapter accepts only HTTP(S) `localhost` or loopback IP base URLs ending at `/v1`, disables ambient proxies, and does not follow redirects. An optional API key is read from a named environment variable; the secret itself is never part of `ProviderConfig` or source code. No provider or model fallback is attempted.

If a later operator explicitly enables the adapter for synthetic/public evaluations, configure a model ID and—only if the service requires it—an environment-variable name for the credential:

```python
from ai_layer import OpenAICompatibleProvider, ProviderConfig

provider = OpenAICompatibleProvider(
    ProviderConfig(
        enabled=True,
        model_id="operator-configured-model-id",
        base_url="http://localhost:20128/v1",
        api_key_env_var="AI_LAYER_API_KEY",
    )
)
```

Do not pass household or user data to this adapter. `localhost` is not proof that the service cannot proxy remotely. The package does not verify server-side routing, model identity, authentication policy, or egress controls; leave the provider disabled until those are independently verified. An enabled adapter is still restricted to explicitly marked synthetic/public context, but the caller is responsible for ensuring that classification is truthful.

### Endpoint evidence and caveats

Repository documentation records these environment observations:

- `GET /v1/models` returned HTTP 200 with a 944-entry, multi-provider catalog; catalog ownership labels included `combo`, `claude`, and `ollama-cloud`.
- `OPTIONS /v1/chat/completions` returned HTTP 204.
- Backend architecture documentation records a prior minimal chat-completions request as successful, using a model ID discovered at runtime. That observation does not establish model identity, authentication requirements, or local-only inference.
- In the earlier AI-layer probe, a malformed `{}` chat request returned HTTP 400 for missing `messages`. A request naming the installed Ollama model `lfm2:24b` also returned HTTP 400; that model ID was absent from the catalog, so this does not prove general chat incompatibility.
- The locally installed Ollama models `lfm2:24b` and `bge-m3:latest` were not listed in that endpoint catalog.

These are not a guarantee of how future requests will route. This package's tests do not repeat any of those requests. No household/user data was sent during the AI-layer probes, and none is sent by the package's tests.

## Backend integration boundary

The backend remains authoritative for identity, participant-to-agent binding, interval state, forecasts, market policy, allocation, validation, human approval, and persistence. It may translate its own authorized state into an `AdvisoryContext` using an opaque run ID, a frozen snapshot reference, the UTC half-open 15-minute interval, typed signals, and evidence references. Invoke separately for each household advocate context and keep identity association in backend state. Do not copy household profiles, raw telemetry, credentials, or orders into the package context.

The backend can consume the returned `AgentOpinion` records as non-authoritative proposals: check the schema/version and evidence references again, attach authenticated principal/provenance outside the model payload, and submit them through its own coordinator and review policy. `AdvisorySummary` is display/audit assistance only. It must not be used as a clearing result or as authorization to write backend state.

This package does not implement market optimization, price formation, settlement, authentication, durable events, retries, or human review. Failures are raised as typed provider/contract errors; the caller must surface or record them. It must not silently replace a failed provider with another endpoint or treat missing advice as approval.
