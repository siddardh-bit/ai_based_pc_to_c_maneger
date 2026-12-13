# Simulation API v1

**Status:** Implemented local simulation contract
**Base path:** `/api/v1`
**Currency:** virtual `SIM`, with 100 minor units per SIM

This stateless API calculates one 15-minute residential energy simulation. It does not create accounts or persist results, and it does not execute trades, move money, contact a utility/grid, or control devices. Keep the service on loopback; authentication and production deployment controls are not implemented.

## Routes

| Method and path | Behavior |
|---|---|
| `GET /health` | Returns `{"status":"ok"}` when the process responds. |
| `POST /api/v1/simulation/clear` | Validates and clears one interval; returns the simulated allocation and cost breakdown. |

FastAPI's generated OpenAPI schema and interactive documentation are available at `/openapi.json` and `/docs` when the service is running.

## Clear request

All fields are required. Unknown fields are rejected.

```json
{
  "interval_start": "2026-12-10T09:30:00Z",
  "currency_code": "SIM",
  "buyers": [
    {
      "buyer_id": "home-a",
      "essential_wh": 1000,
      "flexible_wh": 500
    }
  ],
  "offers": [
    {
      "offer_id": "offer-1",
      "provider_id": "seller-1",
      "available_wh": 800,
      "price_per_kwh": "0.10",
      "partial_allowed": true
    }
  ],
  "grid_fallback": {
    "enabled": true,
    "max_wh": 400,
    "price_per_kwh": "0.80"
  },
  "platform_fee_per_kwh": "0.02"
}
```

| Field | Type | Meaning and validation |
|---|---|---|
| `interval_start` | ISO 8601 timestamp string | Must be timezone-aware UTC and aligned to a 15-minute boundary, with zero seconds and fractional seconds. |
| `currency_code` | string | Must be `SIM`; no real currency is accepted. |
| `buyers` | array | Buyer demand records. `buyer_id` values must be unique within the request. |
| `buyer_id` | string | Non-empty identifier, at most 128 characters. |
| `essential_wh`, `flexible_wh` | integer | Nonnegative whole Wh. Booleans and fractional values are not accepted as integers. |
| `offers` | array | Provider supply records. `offer_id` values must be unique within the request. |
| `offer_id`, `provider_id` | string | Non-empty identifiers, at most 128 characters. |
| `available_wh` | integer | Nonnegative whole Wh available for this interval. |
| `price_per_kwh` | decimal string | Nonnegative decimal price in SIM/kWh. JSON numbers are rejected. |
| `partial_allowed` | boolean | If true, any positive quantity up to the remaining demand may be accepted; otherwise the whole offer is accepted or skipped. |
| `grid_fallback.enabled` | boolean | Whether fallback supply is available after peer offers. |
| `grid_fallback.max_wh` | integer | Nonnegative maximum fallback quantity for this request. |
| `grid_fallback.price_per_kwh` | decimal string | Nonnegative simulated tariff in SIM/kWh. |
| `platform_fee_per_kwh` | decimal string | Nonnegative simulated fee in SIM/kWh; applied only to peer-allocated energy. |

Each buyer record is demand net of behind-the-meter self-consumption. If a participant is also a seller, represent its demand and offer separately. The API does not infer generation, self-trading rules, or meter readings.

## Clear response

For the example above:

```json
{
  "simulation_only": true,
  "interval_start": "2026-12-10T09:30:00Z",
  "currency_code": "SIM",
  "peer_allocations": [
    {
      "offer_id": "offer-1",
      "buyer_id": "home-a",
      "energy_wh": 800,
      "clearing_price_per_kwh": "0.1",
      "amount_minor": 8
    }
  ],
  "grid_allocations": [
    {
      "buyer_id": "home-a",
      "energy_wh": 400,
      "tariff_per_kwh": "0.8",
      "amount_minor": 32
    }
  ],
  "essential_unmet_wh": 0,
  "flexible_curtailed_wh": 300,
  "platform_fee_minor": 2,
  "total_cost_minor": 42,
  "decision_reasons": [
    "Peer offers are ordered by price_per_kwh, provider_id, then offer_id.",
    "Buyer ties are ordered by buyer_id; essential demand is allocated before flexible demand.",
    "The uniform peer clearing price is the highest ask among accepted peer offers.",
    "The platform fee is a separate simulated line computed on peer energy only; fallback energy is excluded.",
    "SIM amounts are rounded half-up to the nearest minor unit.",
    "At least one provider offer was partially accepted to match remaining demand.",
    "Grid fallback was allocated after peer supply and does not affect the peer clearing price."
  ]
}
```

`peer_allocations` contains one record per offer-to-buyer fill. Every accepted peer fill uses the same clearing price: the highest ask among the accepted offers (the marginal accepted peer ask). The response repeats that price on each allocation; when no peer offer is accepted, the list is empty and no peer clearing price applies.

`grid_allocations` is separate and contains one record per buyer receiving fallback energy. Fallback does not change the peer clearing price. `amount_minor` is the rounded charge for that individual allocation. `platform_fee_minor` is calculated over total peer Wh and rounded once. `total_cost_minor` is the sum of all rounded peer and grid allocation amounts plus the platform fee. Amounts are integer SIM minor units; they are simulated, non-payable figures, not a ledger balance.

## Deterministic clearing rules

1. Sort offers by ascending `price_per_kwh`, then `provider_id`, then `offer_id`.
2. Visit buyers in ascending `buyer_id` order. Allocate to essential demand across buyers before allocating to any flexible demand.
3. If an offer allows partial acceptance, accept up to the remaining total demand. Otherwise, accept it only when its full `available_wh` fits the remaining demand; skip it when it does not.
4. Set one uniform peer clearing price to the highest ask of any accepted peer offer.
5. After all peer offers, allocate fallback up to `max_wh` when enabled, again serving essential demand before flexible demand and using buyer ID order.
6. Report residual essential demand as `essential_unmet_wh`; report residual flexible demand as `flexible_curtailed_wh`.
7. Calculate the fee on peer energy only. Fallback energy is excluded. Convert Wh and SIM/kWh to minor units using `Wh × price_per_kWh ÷ 10`, rounding half-up.

ID-based tie-breaking makes identical request content produce stable results regardless of array order. It is not a fairness guarantee. If no demand exists, offers are not accepted. Offers with zero available Wh do not produce allocations. No provider credit, payment instruction, energy loss, or jurisdictional tariff rule is calculated.

## Validation and errors

Malformed payloads, unsupported currency, invalid interval timestamps, negative values, numeric (rather than string) prices, duplicate IDs, and unknown fields receive HTTP `422 Unprocessable Entity` from FastAPI/Pydantic. The response follows FastAPI's standard validation error structure; exact error wording is not a stable contract. There is no persistence, idempotency key, authentication, rate limiting, or durable retry behavior.

## Local development

See [backend README](../../backend/README.md) for environment setup and test commands.
