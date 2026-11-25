"""Production duck construction; scenarios and assertions stay in duck suites."""

import pytest

from tests.drivers.fixtures import (
    application_config, model_responses, provider_client, test_app,
)

from tests.drivers.application import build_duck
from tests.ducks.stats_duck.fixtures import stats_duck


@pytest.fixture
def standard_duck(test_app):
    return build_duck(test_app, "standard-rubber-duck")


@pytest.fixture(params=["standard_duck", "stats_duck"])
def duck(request):
    return request.getfixturevalue(request.param)


@pytest.fixture
def reply_script(duck):
    if duck.name == "stats-duck":
        from tests.ducks.stats_duck.fakes import dataset_responses
        return dataset_responses
    from tests.drivers.provider import response
    return lambda usage=True: [response("Here is the response.", usage=usage)]
