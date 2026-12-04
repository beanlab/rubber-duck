import pytest


def pytest_addoption(parser: pytest.Parser) -> None:
    parser.addoption(
        "--run-live",
        action="store_true",
        help="Enable paid prompt evaluations (requires provider credentials).",
    )
    parser.addoption(
        "--config",
        action="store",
        help="Application config for local duck tests and Discord E2E tests.",
    )


def pytest_collection_modifyitems(config, items):
    if not config.getoption("--run-live"):
        for item in items:
            if item.get_closest_marker("prompt_eval"):
                item.add_marker(pytest.mark.skip(reason="Use --run-live to enable paid prompt evaluations."))
