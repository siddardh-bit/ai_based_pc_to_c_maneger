from copy import deepcopy

from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)


def request_body() -> dict:
    return {
        "interval_start": "2026-12-10T09:30:00Z",
        "currency_code": "SIM",
        "buyers": [
            {
                "buyer_id": "home-a",
                "essential_wh": 0,
                "flexible_wh": 0,
            }
        ],
        "offers": [],
        "grid_fallback": {
            "enabled": False,
            "max_wh": 0,
            "price_per_kwh": "0.80",
        },
        "platform_fee_per_kwh": "0.02",
    }


def clear(body: dict) -> dict:
    response = client.post("/api/v1/simulation/clear", json=body)
    assert response.status_code == 200, response.text
    return response.json()


def test_health_endpoint() -> None:
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_one_offer_splits_across_buyers_and_is_partially_accepted() -> None:
    body = request_body()
    body["buyers"] = [
        {"buyer_id": "home-a", "essential_wh": 4_000, "flexible_wh": 0},
        {"buyer_id": "home-b", "essential_wh": 4_000, "flexible_wh": 0},
    ]
    body["offers"] = [
        {
            "offer_id": "offer-1",
            "provider_id": "seller-1",
            "available_wh": 6_000,
            "price_per_kwh": "0.10",
            "partial_allowed": True,
        }
    ]

    result = clear(body)

    assert result["simulation_only"] is True
    assert [
        (fill["offer_id"], fill["buyer_id"], fill["energy_wh"])
        for fill in result["peer_allocations"]
    ] == [
        ("offer-1", "home-a", 4_000),
        ("offer-1", "home-b", 2_000),
    ]
    assert {fill["clearing_price_per_kwh"] for fill in result["peer_allocations"]} == {
        "0.1"
    }
    assert result["essential_unmet_wh"] == 2_000
    assert result["flexible_curtailed_wh"] == 0
    assert result["platform_fee_minor"] == 12
    assert result["total_cost_minor"] == 72


def test_non_partial_offer_is_fully_accepted_or_skipped() -> None:
    body = request_body()
    body["buyers"][0]["essential_wh"] = 2_000
    body["offers"] = [
        {
            "offer_id": "large-lot",
            "provider_id": "seller-a",
            "available_wh": 3_000,
            "price_per_kwh": "0.10",
            "partial_allowed": False,
        },
        {
            "offer_id": "small-lot",
            "provider_id": "seller-b",
            "available_wh": 2_000,
            "price_per_kwh": "0.20",
            "partial_allowed": False,
        },
    ]

    result = clear(body)

    assert [
        (fill["offer_id"], fill["energy_wh"])
        for fill in result["peer_allocations"]
    ] == [("small-lot", 2_000)]
    assert result["peer_allocations"][0]["clearing_price_per_kwh"] == "0.2"
    assert result["essential_unmet_wh"] == 0
    assert any("full acceptance was skipped" in reason for reason in result["decision_reasons"])


def test_equal_price_tie_break_is_deterministic_across_input_order() -> None:
    body = request_body()
    body["buyers"] = [
        {"buyer_id": "home-b", "essential_wh": 1_000, "flexible_wh": 0},
        {"buyer_id": "home-a", "essential_wh": 1_000, "flexible_wh": 0},
    ]
    body["offers"] = [
        {
            "offer_id": "offer-b",
            "provider_id": "seller-b",
            "available_wh": 1_000,
            "price_per_kwh": "0.10",
            "partial_allowed": True,
        },
        {
            "offer_id": "offer-a",
            "provider_id": "seller-a",
            "available_wh": 1_000,
            "price_per_kwh": "0.10",
            "partial_allowed": True,
        },
    ]
    reversed_body = deepcopy(body)
    reversed_body["buyers"].reverse()
    reversed_body["offers"].reverse()

    first = clear(body)
    second = clear(reversed_body)

    assert first == second
    assert [
        (fill["offer_id"], fill["buyer_id"])
        for fill in first["peer_allocations"]
    ] == [("offer-a", "home-a"), ("offer-b", "home-b")]


def test_essential_demand_precedes_flexible_demand() -> None:
    body = request_body()
    body["buyers"] = [
        {"buyer_id": "home-a", "essential_wh": 2_000, "flexible_wh": 5_000},
        {"buyer_id": "home-b", "essential_wh": 3_000, "flexible_wh": 0},
    ]
    body["offers"] = [
        {
            "offer_id": "peer",
            "provider_id": "seller",
            "available_wh": 4_000,
            "price_per_kwh": "0.10",
            "partial_allowed": True,
        }
    ]

    result = clear(body)

    assert [(fill["buyer_id"], fill["energy_wh"]) for fill in result["peer_allocations"]] == [
        ("home-a", 2_000),
        ("home-b", 2_000),
    ]
    assert result["essential_unmet_wh"] == 1_000
    assert result["flexible_curtailed_wh"] == 5_000


def test_grid_fallback_is_last_resort_separate_from_peer_price_and_fee() -> None:
    body = request_body()
    body["buyers"] = [
        {"buyer_id": "home-a", "essential_wh": 3_000, "flexible_wh": 2_000}
    ]
    body["offers"] = [
        {
            "offer_id": "peer",
            "provider_id": "seller",
            "available_wh": 1_000,
            "price_per_kwh": "0.10",
            "partial_allowed": True,
        }
    ]
    body["grid_fallback"] = {
        "enabled": True,
        "max_wh": 2_000,
        "price_per_kwh": "0.80",
    }
    body["platform_fee_per_kwh"] = "0.02"

    result = clear(body)

    assert result["peer_allocations"][0]["clearing_price_per_kwh"] == "0.1"
    assert result["peer_allocations"][0]["energy_wh"] == 1_000
    assert result["grid_allocations"] == [
        {
            "buyer_id": "home-a",
            "energy_wh": 2_000,
            "tariff_per_kwh": "0.8",
            "amount_minor": 160,
        }
    ]
    assert result["essential_unmet_wh"] == 0
    assert result["flexible_curtailed_wh"] == 2_000
    assert result["platform_fee_minor"] == 2
    assert result["total_cost_minor"] == 172


def test_utc_quarter_hour_and_strict_values_are_validated() -> None:
    invalid_cases = [
        ("2026-12-10T09:31:00Z", "unaligned interval"),
        ("2026-12-10T09:30:00", "naive timestamp"),
        ("2026-12-10T11:30:00+02:00", "non-UTC offset"),
    ]
    for interval_start, _label in invalid_cases:
        body = request_body()
        body["interval_start"] = interval_start
        response = client.post("/api/v1/simulation/clear", json=body)
        assert response.status_code == 422

    negative = request_body()
    negative["buyers"][0]["essential_wh"] = -1
    assert client.post("/api/v1/simulation/clear", json=negative).status_code == 422

    numeric_price = request_body()
    numeric_price["grid_fallback"]["price_per_kwh"] = 0.8
    assert client.post("/api/v1/simulation/clear", json=numeric_price).status_code == 422

    unsupported_currency = request_body()
    unsupported_currency["currency_code"] = "USD"
    assert client.post(
        "/api/v1/simulation/clear", json=unsupported_currency
    ).status_code == 422

    unknown_field = request_body()
    unknown_field["unexpected"] = True
    assert client.post("/api/v1/simulation/clear", json=unknown_field).status_code == 422


def test_half_up_rounding_to_sim_minor_units() -> None:
    body = request_body()
    body["buyers"][0]["essential_wh"] = 50
    body["offers"] = [
        {
            "offer_id": "tiny",
            "provider_id": "seller",
            "available_wh": 50,
            "price_per_kwh": "0.10",
            "partial_allowed": True,
        }
    ]
    body["platform_fee_per_kwh"] = "0"

    result = clear(body)

    assert result["peer_allocations"][0]["amount_minor"] == 1
    assert result["platform_fee_minor"] == 0
    assert result["total_cost_minor"] == 1
