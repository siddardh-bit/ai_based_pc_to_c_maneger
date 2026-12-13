"""FastAPI application for the residential energy simulation MVP."""

from fastapi import FastAPI

from app.clearing import clear_simulation
from app.schemas import SimulationClearRequest, SimulationClearResponse

app = FastAPI(
    title="Residential Energy Simulation API",
    version="1.0.0",
    description=(
        "Stateless simulation only. This API does not execute trades, payments, "
        "utility calls, grid commands, or device control."
    ),
)


@app.get("/health", tags=["health"])
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.post(
    "/api/v1/simulation/clear",
    response_model=SimulationClearResponse,
    tags=["simulation"],
)
def clear_interval(
    request: SimulationClearRequest,
) -> SimulationClearResponse:
    return clear_simulation(request)
