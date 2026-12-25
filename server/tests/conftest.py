import pytest

from ontagio import auth

REAL_COST = auth._N


@pytest.fixture(autouse=True)
def cheap_passwords(monkeypatch):
    """Only the tests use a cheap hash; test_password_cost checks the real value."""
    monkeypatch.setattr(auth, "_N", 2**8)
