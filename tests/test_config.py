"""The plugin's settings: read from the environment and checked at startup.
Only the last test needs the server."""

import asyncio

import nemo_relay.plugin
import pytest
import requests

from config import PROJECT_ROOT, project_path_setting, required_setting
from plugin import policy_checker_plugin


def test_required_setting_returns_the_value(monkeypatch):
    monkeypatch.setenv("SOME_SETTING", "value")
    assert required_setting("SOME_SETTING") == "value"


@pytest.mark.parametrize("value", [None, ""])
def test_required_setting_that_is_missing_or_empty_is_an_error(monkeypatch, value):
    if value is None:
        monkeypatch.delenv("SOME_SETTING", raising=False)
    else:
        monkeypatch.setenv("SOME_SETTING", value)
    with pytest.raises(ValueError, match="Missing required setting: SOME_SETTING"):
        required_setting("SOME_SETTING")


def test_relative_path_setting_is_relative_to_the_project_root(monkeypatch):
    monkeypatch.setenv("SOME_PATH", "plugin.toml")
    assert project_path_setting("SOME_PATH") == PROJECT_ROOT / "plugin.toml"


def test_absolute_path_setting_is_kept(monkeypatch, tmp_path):
    monkeypatch.setenv("SOME_PATH", str(tmp_path))
    assert project_path_setting("SOME_PATH") == tmp_path


def test_plugin_reads_its_settings(monkeypatch):
    monkeypatch.setenv("GOVERNANCEKIT_BASE_URL", "http://127.0.0.1:9999/")
    monkeypatch.setenv("GOVERNANCEKIT_REQUEST_TIMEOUT_SECONDS", "2.5")

    plugin = policy_checker_plugin()

    assert plugin.base_url == "http://127.0.0.1:9999"  # trailing / removed
    assert plugin.request_timeout == 2.5
    assert plugin.model_path.is_file()


@pytest.mark.parametrize(
    "setting",
    [
        "GOVERNANCEKIT_BASE_URL",
        "GOVERNANCEKIT_ADMIN_USERNAME",
        "GOVERNANCEKIT_ADMIN_PASSWORD",
        "GOVERNANCEKIT_MODEL_PATH",
        "GOVERNANCEKIT_REQUEST_TIMEOUT_SECONDS",
    ],
)
def test_plugin_refuses_to_start_without_a_setting(monkeypatch, setting):
    monkeypatch.delenv(setting)
    with pytest.raises(ValueError, match=setting):
        policy_checker_plugin()


@pytest.mark.parametrize("timeout", ["ten", "0", "-1"])
def test_plugin_refuses_a_timeout_that_is_not_a_positive_number(monkeypatch, timeout):
    monkeypatch.setenv("GOVERNANCEKIT_REQUEST_TIMEOUT_SECONDS", timeout)
    with pytest.raises(ValueError, match="must be a positive number"):
        policy_checker_plugin()


def test_plugin_refuses_a_model_file_that_does_not_exist(monkeypatch):
    monkeypatch.setenv("GOVERNANCEKIT_MODEL_PATH", "no/such/model.decl")
    with pytest.raises(FileNotFoundError, match="model not found"):
        policy_checker_plugin()


def test_plugin_does_not_start_with_a_wrong_admin_password(monkeypatch, server):
    monkeypatch.setenv("GOVERNANCEKIT_ADMIN_PASSWORD", "wrong")

    async def start():
        config = nemo_relay.plugin.PluginConfig()
        toml = str(PROJECT_ROOT / "plugin.toml")
        activation = await nemo_relay.plugin.initialize(config, toml)
        await activation.close()

    with pytest.raises((requests.HTTPError, RuntimeError), match="401"):
        asyncio.run(start())
