"""
Shared test setup.

The tests run the real plugin against a real GovernanceKit server. The server
is started once, in a background thread on a free port, and every test gets
a freshly started plugin. Nothing here needs a .env file or a server you
started yourself.
"""

import asyncio
import inspect
import os
import socket
import sys
import threading
import time
from dataclasses import dataclass
from pathlib import Path

import pytest
import requests

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT / "src"))

ADMIN_PASSWORD = "test-admin-secret"

# The plugin's settings. Set before config.py is imported: its load_dotenv()
# keeps values that are already set, so your own .env doesn't change the tests.
# The base URL is filled in once the test server has started.
os.environ.update(
    {
        "GOVERNANCEKIT_BASE_URL": "http://127.0.0.1:1",
        "GOVERNANCEKIT_ADMIN_USERNAME": "admin",
        "GOVERNANCEKIT_ADMIN_PASSWORD": ADMIN_PASSWORD,
        "GOVERNANCEKIT_MODEL_PATH": "dependencies/governancekit/scenarios/mp.decl",
        "GOVERNANCEKIT_REQUEST_TIMEOUT_SECONDS": "10",
        "NEMO_RELAY_CONFIG_PATH": "plugin.toml",
    }
)

import nemo_relay
import nemo_relay.plugin
import uvicorn
from governancekit.server.main import create_app

from plugin import policy_checker_plugin

PLUGIN_TOML = str(PROJECT_ROOT / "plugin.toml")


class _FreshPlugin:
    """
    NeMo Relay allows registering a plugin name only once per process, so this
    is registered once and creates a new policy_checker_plugin every time the
    plugin is started. `current` is the one of the latest start.
    """

    current: policy_checker_plugin | None = None

    def validate(self, config):
        return []

    def register(self, config, context):
        _FreshPlugin.current = policy_checker_plugin()
        _FreshPlugin.current.register(config, context)


class GovernanceKit:
    """The test server, with the admin calls the tests use to look at it."""

    def __init__(self, base_url: str) -> None:
        self.base_url = base_url
        response = requests.post(
            f"{base_url}/token",
            data={"username": "admin", "password": ADMIN_PASSWORD},
            timeout=10,
        )
        response.raise_for_status()
        self._headers = {"Authorization": f"Bearer {response.json()['access_token']}"}

    def get(self, path: str) -> dict:
        response = requests.get(
            f"{self.base_url}{path}", headers=self._headers, timeout=10
        )
        response.raise_for_status()
        return response.json()

    def traces(self) -> list[dict]:
        return self.get("/traces")["traces"]

    def audit(self, trace_id: str) -> list[dict]:
        return self.get(f"/traces/{trace_id}/audit")["auditLog"]


@dataclass
class Result:
    """What one run of a scenario left on the server."""

    plugin: policy_checker_plugin
    traces: list[dict]  # the traces this run created, oldest first
    server: GovernanceKit

    @property
    def trace(self) -> dict:
        """The only trace of this run."""
        assert len(self.traces) == 1, f"expected one trace, got {len(self.traces)}"
        return self.traces[0]

    def agent_names(self, trace: dict) -> set[str]:
        names = {agent.agent_id: name for name, agent in self.plugin._agents.items()}
        return {names[agent_id] for agent_id in trace["agent_ids"]}

    def audit(self, trace: dict) -> list[dict]:
        return self.server.audit(trace["trace_id"])

    def begins(self, trace: dict) -> list[tuple[str, str]]:
        """(activity, decision) of every begin request on the trace, in order."""
        return [
            (entry["activity"], entry["decision"])
            for entry in self.audit(trace)
            if entry["action"] == "begin"
        ]

    def finishes(self, trace: dict) -> list[str]:
        """The status of every finished activity on the trace, in order."""
        return [
            entry["status"]
            for entry in self.audit(trace)
            if entry["action"] == "finish"
        ]


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture(scope="session")
def server():
    """A real GovernanceKit server, running for the whole test session."""
    port = _free_port()
    app = create_app(admin_secret=ADMIN_PASSWORD)
    uv = uvicorn.Server(
        uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning")
    )
    thread = threading.Thread(target=uv.run, daemon=True)
    thread.start()
    deadline = time.monotonic() + 15
    while not uv.started:
        if not thread.is_alive() or time.monotonic() > deadline:
            raise RuntimeError("the GovernanceKit test server did not start")
        time.sleep(0.05)

    base_url = f"http://127.0.0.1:{port}"
    os.environ["GOVERNANCEKIT_BASE_URL"] = base_url
    nemo_relay.plugin.register("policy_checker_plugin", _FreshPlugin())
    yield GovernanceKit(base_url)

    uv.should_exit = True
    thread.join(timeout=10)


@pytest.fixture
def run_scenario(server):
    """
    Runs `scenario` with the plugin started, the way src/main.py does, and
    returns a Result. `scenario` is an async function that takes no arguments,
    or one: the running plugin, to act as admin through it (add_agent etc.).
    """

    def run(scenario) -> Result:
        before = {trace["trace_id"] for trace in server.traces()}

        async def with_plugin() -> None:
            config = nemo_relay.plugin.PluginConfig()
            nemo_relay.plugin.validate(config, PLUGIN_TOML)
            activation = await nemo_relay.plugin.initialize(config, PLUGIN_TOML)
            try:
                if inspect.signature(scenario).parameters:
                    await scenario(_FreshPlugin.current)
                else:
                    await scenario()
                # Delivers the last scope events, so ended cases end their trace
                await nemo_relay.subscribers.flush_async()
            finally:
                await activation.close()

        asyncio.run(with_plugin())
        new = [trace for trace in server.traces() if trace["trace_id"] not in before]
        new.sort(key=lambda trace: trace["started_at"])
        return Result(plugin=_FreshPlugin.current, traces=new, server=server)

    return run
