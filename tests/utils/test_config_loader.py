"""Local/S3 configuration includes use production parsing and merging."""

import io
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from src.utils import config_loader


@pytest.mark.parametrize("location", [
    "local", "s3-prefix",
    pytest.param("s3-root", marks=pytest.mark.xfail(
        strict=True, reason="Production S3 includes require a key prefix; src changes are prohibited.",
    )),
])
def test_includes_selection_and_overrides(tmp_path, monkeypatch, location):
    files = {
        "base.yaml": "ducks:\n  standard:\n    model: default\n    prompt: base.md\nvalues: [1, 2]\n",
        "config.yaml": (
            "$include: base.yaml\nducks:\n  standard:\n    model: candidate\n"
            "selected:\n  $include: base.yaml@$.values\n"
        ),
    }
    remote = location != "local"
    prefix = "environments/test/" if location == "s3-prefix" else ""
    if remote:
        get_object = Mock(side_effect=lambda *, Bucket, Key: {
            "Body": io.BytesIO(files[Key.removeprefix(prefix)].encode()),
        })
        client = Mock(return_value=SimpleNamespace(get_object=get_object))
        monkeypatch.setattr(config_loader.boto3, "client", client)
        path = f"s3://test-configs/{prefix}config.yaml"
    else:
        for name, content in files.items():
            (tmp_path / name).write_text(content)
        path = str(tmp_path / "config.yaml")
    config = config_loader.load_configuration(path)
    assert config == {
        "ducks": {"standard": {"model": "candidate", "prompt": "base.md"}},
        "values": [1, 2], "selected": [1, 2],
    }
    if remote:
        assert all(call.kwargs["Bucket"] == "test-configs" for call in get_object.call_args_list)
        assert {call.kwargs["Key"] for call in get_object.call_args_list} == {prefix + name for name in files}


def test_include_cycle_is_rejected(tmp_path):
    (tmp_path / "a.yaml").write_text("$include: b.yaml\n")
    (tmp_path / "b.yaml").write_text("$include: a.yaml\n")
    with pytest.raises(ValueError, match="Cyclic"):
        config_loader.load_configuration(str(tmp_path / "a.yaml"))
