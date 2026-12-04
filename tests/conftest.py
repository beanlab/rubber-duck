"""Shared pytest settings and lazily constructed application fixtures."""

import os

import pytest

# Offline collection must not query EC2 for credentials while importing the S3 adapter.
os.environ.setdefault("AWS_EC2_METADATA_DISABLED", "true")

pytest_plugins = ["tests.drivers.fixtures"]


@pytest.fixture
def anyio_backend():
    return "asyncio"
