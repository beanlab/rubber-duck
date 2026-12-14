"""Production configuration assembly without Discord or external providers."""

from copy import deepcopy
from types import SimpleNamespace

import pytest

from src import main
from src.metrics.feedback_manager import FeedbackManager
from src.workflows.standard_duck.standard_duck_workflow import StandardDuckWorkflow
from src.workflows.stats_duck.stats_duck_workflow import StatsDuckWorkflow

pytestmark = pytest.mark.anyio


@pytest.fixture
def services(test_app):
    return dict(
        message_handler=test_app.messages, metrics_handler=test_app.metrics,
        responses_api=test_app.responses_api, containers=test_app.containers,
        sql_session=test_app.session, feedback_manager=test_app.feedback,
    )


async def test_named_and_inline_channel_builders(test_app, services):
    standard = deepcopy(test_app.config["ducks"]["standard-rubber-duck"])
    services["containers"] = {"stats-python-sandbox": SimpleNamespace(get_dataset_inventory=lambda: [])}
    config = {
        "duck-factories": test_app.config["duck-factories"],
        "ducks": {"standard": standard, "stats": test_app.config["ducks"]["stats-duck"]},
        "servers": {"test": {"channels": {
            "one": {"channel_id": 10, "duck": "standard"},
            "two": {"channel_id": 20, "duck": "standard"},
            "custom": {"channel_id": 30, "duck": deepcopy(standard)},
            "unused": {"channel_id": 40},
            "statistics": {"channel_id": 50, "duck": "stats"},
        }}},
    }
    factories = main.build_duck_factories(config)
    assert set(factories) == set(config["duck-factories"])
    named = main.build_ducks(config, duck_factories=factories, **services)
    inline = main.build_channel_custom_ducks(
        config, duck_factories=factories, **services
    )
    assert set(named) == {10, 20, 50} and named[10] is named[20]
    assert isinstance(named[10], StandardDuckWorkflow)
    assert isinstance(named[50], StatsDuckWorkflow)
    assert set(inline) == {30} and inline[30].name == "channel-30"
    assert inline[30] is not named[10]


@pytest.mark.parametrize("factory_path, error", [
    ("missing-colon", ValueError),
    ("src.main:missing_factory", ImportError),
    ("missing.module:ConversationReviewWorkflow", ImportError),
    ("src.main:CONVERSATION_REVIEW_FACTORY_NAME", TypeError),
])
async def test_invalid_factory_is_rejected(test_app, factory_path, error):
    config = {"duck-factories": {"test-factory": {"builder": factory_path}}}
    with pytest.raises(error):
        main.build_duck_factories(config)


async def test_unknown_factory_name_is_rejected(test_app, services):
    definition = deepcopy(test_app.config["ducks"]["standard-rubber-duck"])
    definition["duck-factory"] = "missing-factory"
    with pytest.raises(KeyError, match="unknown duck factory 'missing-factory'"):
        main._build_duck("standard", definition, test_app.config, {}, **services)


async def test_builder_must_return_the_configured_name(test_app, services, monkeypatch):
    monkeypatch.setattr(
        "src.workflows.standard_duck.standard_duck_workflow.StandardDuckWorkflow.build",
        lambda *_args, **_kwargs: SimpleNamespace(name="wrong"),
    )
    definition = test_app.config["ducks"]["standard-rubber-duck"]
    factories = main.build_duck_factories(test_app.config)
    with pytest.raises(ValueError, match="returned a duck named"):
        main._build_duck(
            "expected", definition, test_app.config, factories, **services
        )


async def test_unknown_named_duck_is_rejected(test_app, services):
    config = {
        "duck-factories": test_app.config["duck-factories"],
        "ducks": {"standard": test_app.config["ducks"]["standard-rubber-duck"]},
        "servers": {"test": {"channels": {"bad": {"channel_id": 10, "duck": "missing"}}}},
    }
    with pytest.raises(KeyError, match="was not built"):
        main.build_ducks(
            config,
            duck_factories=main.build_duck_factories(config),
            **services,
        )


async def test_feedback_targets_are_opt_in_and_deduplicated(test_app):
    review = {
        "duck-factory": main.CONVERSATION_REVIEW_FACTORY_NAME,
        "settings": {"target_channel_ids": [10, 20]},
    }
    config = {"ducks": {"review": review}, "servers": {"test": {"channels": {
        "inline": {"channel_id": 40, "duck": review},
    }}}}
    with main._build_feedback_queues(config, test_app.session) as queues:
        assert set(queues) == {10, 20}
        manager = FeedbackManager(queues)
        for channel_id in [10, 20, 30]:
            manager.remember_conversation({"parent_channel_id": channel_id})
        assert [manager.get_length(channel) for channel in [10, 20, 30]] == [1, 1, 0]


def test_cache_cleaner_is_optional_and_deduplicates_instances():
    assert main.build_cache_cleaner([], {}) is None
    cache = object()
    cleaner = main.build_cache_cleaner(
        [cache, cache], {"cache_cleanup_settings": {"cleanup_hour": 4, "cleanup_minute": 5}},
    )
    assert cleaner._tool_caches == [cache]
    assert (cleaner._cleanup_hour, cleaner._cleanup_minute) == (4, 5)
