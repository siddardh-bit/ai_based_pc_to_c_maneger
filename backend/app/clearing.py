"""Pure deterministic matching and simulated accounting."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal, ROUND_HALF_UP, localcontext

from app.schemas import (
    GridAllocation,
    PeerAllocation,
    SimulationClearRequest,
    SimulationClearResponse,
)

_ONE_MINOR_UNIT = Decimal("1")
_TEN = Decimal("10")


@dataclass
class _BuyerDemand:
    buyer_id: str
    essential_remaining_wh: int
    flexible_remaining_wh: int


@dataclass(frozen=True)
class _PeerFill:
    offer_id: str
    buyer_id: str
    energy_wh: int


def _amount_minor(energy_wh: int, price_per_kwh: Decimal) -> int:
    """Convert Wh * SIM/kWh to SIM minor units, rounded half-up."""
    precision = max(50, len(str(energy_wh)) + len(price_per_kwh.as_tuple().digits) + 8)
    with localcontext() as context:
        context.prec = precision
        amount = (
            Decimal(energy_wh) * price_per_kwh / _TEN
        ).quantize(_ONE_MINOR_UNIT, rounding=ROUND_HALF_UP)
    return int(amount)


def _remaining_demand(demands: list[_BuyerDemand]) -> int:
    return sum(
        demand.essential_remaining_wh + demand.flexible_remaining_wh
        for demand in demands
    )


def clear_simulation(request: SimulationClearRequest) -> SimulationClearResponse:
    """Clear peer offers by cost, then use grid fallback for residual demand."""
    demands = [
        _BuyerDemand(
            buyer_id=buyer.buyer_id,
            essential_remaining_wh=buyer.essential_wh,
            flexible_remaining_wh=buyer.flexible_wh,
        )
        for buyer in sorted(request.buyers, key=lambda item: item.buyer_id)
    ]

    sorted_offers = sorted(
        request.offers,
        key=lambda offer: (
            offer.price_per_kwh,
            offer.provider_id,
            offer.offer_id,
        ),
    )
    peer_fills: list[_PeerFill] = []
    accepted_peer_prices: list[Decimal] = []
    skipped_full_offers = False
    partially_accepted = False

    for offer in sorted_offers:
        remaining_demand_wh = _remaining_demand(demands)
        if remaining_demand_wh == 0:
            break
        if offer.available_wh == 0:
            continue

        if offer.partial_allowed:
            accepted_wh = min(offer.available_wh, remaining_demand_wh)
        elif offer.available_wh <= remaining_demand_wh:
            accepted_wh = offer.available_wh
        else:
            skipped_full_offers = True
            continue

        if accepted_wh == 0:
            continue

        accepted_peer_prices.append(offer.price_per_kwh)
        partially_accepted = partially_accepted or accepted_wh < offer.available_wh
        to_allocate_wh = accepted_wh

        for priority in ("essential_remaining_wh", "flexible_remaining_wh"):
            for demand in demands:
                available_demand_wh = getattr(demand, priority)
                fill_wh = min(available_demand_wh, to_allocate_wh)
                if fill_wh == 0:
                    continue
                setattr(demand, priority, available_demand_wh - fill_wh)
                to_allocate_wh -= fill_wh
                peer_fills.append(
                    _PeerFill(
                        offer_id=offer.offer_id,
                        buyer_id=demand.buyer_id,
                        energy_wh=fill_wh,
                    )
                )
                if to_allocate_wh == 0:
                    break
            if to_allocate_wh == 0:
                break

    marginal_peer_price = (
        max(accepted_peer_prices) if accepted_peer_prices else None
    )
    peer_allocations: list[PeerAllocation] = []
    if marginal_peer_price is not None:
        peer_allocations = [
            PeerAllocation(
                offer_id=fill.offer_id,
                buyer_id=fill.buyer_id,
                energy_wh=fill.energy_wh,
                clearing_price_per_kwh=marginal_peer_price,
                amount_minor=_amount_minor(fill.energy_wh, marginal_peer_price),
            )
            for fill in peer_fills
        ]

    grid_allocations_by_buyer: dict[str, int] = {}
    grid_remaining_wh = (
        request.grid_fallback.max_wh if request.grid_fallback.enabled else 0
    )
    for priority in ("essential_remaining_wh", "flexible_remaining_wh"):
        for demand in demands:
            if grid_remaining_wh == 0:
                break
            available_demand_wh = getattr(demand, priority)
            fill_wh = min(available_demand_wh, grid_remaining_wh)
            if fill_wh == 0:
                continue
            setattr(demand, priority, available_demand_wh - fill_wh)
            grid_remaining_wh -= fill_wh
            grid_allocations_by_buyer[demand.buyer_id] = (
                grid_allocations_by_buyer.get(demand.buyer_id, 0) + fill_wh
            )

    grid_allocations = [
        GridAllocation(
            buyer_id=buyer_id,
            energy_wh=energy_wh,
            tariff_per_kwh=request.grid_fallback.price_per_kwh,
            amount_minor=_amount_minor(
                energy_wh, request.grid_fallback.price_per_kwh
            ),
        )
        for buyer_id, energy_wh in sorted(grid_allocations_by_buyer.items())
    ]

    peer_energy_wh = sum(fill.energy_wh for fill in peer_fills)
    platform_fee_minor = _amount_minor(
        peer_energy_wh, request.platform_fee_per_kwh
    )
    total_cost_minor = (
        sum(allocation.amount_minor for allocation in peer_allocations)
        + sum(allocation.amount_minor for allocation in grid_allocations)
        + platform_fee_minor
    )

    decision_reasons = [
        "Peer offers are ordered by price_per_kwh, provider_id, then offer_id.",
        "Buyer ties are ordered by buyer_id; essential demand is allocated before flexible demand.",
        "The uniform peer clearing price is the highest ask among accepted peer offers.",
        "The platform fee is a separate simulated line computed on peer energy only; fallback energy is excluded.",
        "SIM amounts are rounded half-up to the nearest minor unit.",
    ]
    if partially_accepted:
        decision_reasons.append(
            "At least one provider offer was partially accepted to match remaining demand."
        )
    if skipped_full_offers:
        decision_reasons.append(
            "At least one offer requiring full acceptance was skipped because remaining demand was insufficient."
        )
    if grid_allocations:
        decision_reasons.append(
            "Grid fallback was allocated after peer supply and does not affect the peer clearing price."
        )
    elif request.grid_fallback.enabled and _remaining_demand(demands) > 0:
        decision_reasons.append(
            "Grid fallback had no available capacity for the remaining demand."
        )
    elif not request.grid_fallback.enabled and _remaining_demand(demands) > 0:
        decision_reasons.append(
            "Grid fallback was disabled; remaining essential demand is unmet and flexible demand is curtailed."
        )
    if not peer_allocations:
        decision_reasons.append(
            "No peer energy was accepted; no peer clearing price applies."
        )

    return SimulationClearResponse(
        interval_start=request.interval_start,
        currency_code=request.currency_code,
        peer_allocations=peer_allocations,
        grid_allocations=grid_allocations,
        essential_unmet_wh=sum(
            demand.essential_remaining_wh for demand in demands
        ),
        flexible_curtailed_wh=sum(
            demand.flexible_remaining_wh for demand in demands
        ),
        platform_fee_minor=platform_fee_minor,
        total_cost_minor=total_cost_minor,
        decision_reasons=decision_reasons,
    )
