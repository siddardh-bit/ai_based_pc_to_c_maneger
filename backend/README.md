# Simulation backend

This is the first runnable backend MVP for a jurisdiction-neutral residential prosumer simulation. It exposes a stateless FastAPI service; it does not persist requests or call AI/model, utility, grid, payment, or device-control services.

## Requirements

- Python 3.11 or newer
- A network connection to install the Python package dependencies

## Install and run

From the repository root in PowerShell:

```powershell
python -m venv backend\.venv
backend\.venv\Scripts\Activate.ps1
python -m pip install -e "backend[dev]"
python -m uvicorn app.main:app --app-dir backend --reload
```

The development server binds to `127.0.0.1` by default. Check `GET http://127.0.0.1:8000/health`, use `POST http://127.0.0.1:8000/api/v1/simulation/clear`, or open the generated API reference at `http://127.0.0.1:8000/docs`.

The endpoint accepts one complete interval per request and returns a deterministic simulated result. It does not create an account, save a market, or execute a transaction. Keep it on loopback; authentication and production deployment controls are not implemented.

## Test

From the repository root:

```powershell
python -m pytest backend\tests -q
```

Tests cover split and partial offers, deterministic tie-breaking, essential/flexible priority, separate fallback and fee accounting, input validation, UTC interval alignment, and minor-unit rounding.

## Contract

See [Simulation API v1](../docs/api/simulation-v1.md) for request/response fields, matching and accounting rules, validation, and error behavior. The API accepts only virtual currency `SIM`; all amounts are simulated and non-payable.
