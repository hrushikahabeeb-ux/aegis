"""Unit tests for the demo service.

To demo a failing Unit Tests stage, break ``add`` in app.py (see DEMO 1) and push.
AegisCI will diagnose the failure, propose a one-line fix, and wait for approval.
"""

import pytest
from fastapi.testclient import TestClient

from app import add, apply_discount, app

client = TestClient(app)


def test_add() -> None:
    assert add(2, 3) == 5


def test_add_negative() -> None:
    assert add(-4, 1) == -3


def test_discount() -> None:
    assert apply_discount(200.0, 25) == 150.0


def test_discount_rejects_out_of_range() -> None:
    with pytest.raises(ValueError):
        apply_discount(10.0, 120)


def test_health_endpoint() -> None:
    assert client.get("/healthz").json() == {"status": "ok"}


def test_add_endpoint() -> None:
    assert client.get("/add", params={"a": 20, "b": 22}).json() == {"result": 42}
