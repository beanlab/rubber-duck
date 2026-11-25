"""Settings shared by all test suites; application fixtures are scoped locally."""

import os

import pytest

# Offline collection must not query EC2 for credentials while importing the S3 adapter.
os.environ.setdefault("AWS_EC2_METADATA_DISABLED", "true")


@pytest.fixture
def anyio_backend():
    return "asyncio"
