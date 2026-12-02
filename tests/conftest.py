from __future__ import annotations

import os

import pytest

os.environ.setdefault("JWT_SECRET", "test-only-secret-that-is-longer-than-32-characters")
os.environ.setdefault("ENABLE_CONSUMER", "false")


@pytest.fixture
def jwt_secret() -> str:
    return "test-only-secret-that-is-longer-than-32-characters"
