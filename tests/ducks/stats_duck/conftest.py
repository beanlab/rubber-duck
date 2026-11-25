"""Stats case data; shared application construction lives in the parent fixtures."""

import pytest

@pytest.fixture
def sandbox(test_app, stats_duck):
    return test_app.containers["stats-python-sandbox"]


@pytest.fixture
def mean_order():
    return {"data": "cereal.csv", "analysis": "mean", "args": {"column": "calories"}}


@pytest.fixture
def mean_code(sandbox):
    path = sandbox.get_dataset_inventory()[0]["path"]
    return f"import pandas as pd\nprint(pd.read_csv({path!r})['calories'].mean())"
