"""Tiny pricing service used to demo AegisCI self-healing.

Demo failure triggers (commit one at a time to main):
  1. Unit test  : in ``add`` change ``a + b`` to ``a - b``.
  2. Missing dep: uncomment ``import orjson`` below without touching requirements.txt.
  3. Dockerfile : see the hint in Dockerfile.
"""

from fastapi import FastAPI

# import orjson  # DEMO 2: uncomment to break the Build stage (orjson is not in requirements.txt)

app = FastAPI(title="AegisCI demo service")


def add(a: int, b: int) -> int:
    return a + b  # DEMO 1: change to a - b to break Unit Tests


def apply_discount(price: float, percent: float) -> float:
    if not 0 <= percent <= 100:
        raise ValueError("percent must be between 0 and 100")
    return round(price * (1 - percent / 100), 2)


@app.get("/healthz")
def healthz() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/add")
def add_endpoint(a: int, b: int) -> dict[str, int]:
    return {"result": add(a, b)}


@app.get("/price")
def price_endpoint(price: float, discount: float = 0) -> dict[str, float]:
    return {"price": apply_discount(price, discount)}
