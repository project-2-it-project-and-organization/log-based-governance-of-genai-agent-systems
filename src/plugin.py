from typing import Any

import nemo_relay
import requests
from governancekit.engine import (
    MonitorRegistry,
)

from config import project_path_setting, required_setting


# The conditional execution guardrail plugin
class policy_checker_plugin:
    # https://docs.nvidia.com/nemo/relay/build-plugins/fundamentals/plugin-shape

    def __init__(self) -> None:
        self.base_url = required_setting("GOVERNANCEKIT_BASE_URL").rstrip("/")
        self.admin_username = required_setting("GOVERNANCEKIT_ADMIN_USERNAME")
        self.admin_password = required_setting("GOVERNANCEKIT_ADMIN_PASSWORD")
        self.agent_name = required_setting("GOVERNANCEKIT_AGENT_NAME")
        self.model_path = project_path_setting("GOVERNANCEKIT_MODEL_PATH")
        if not self.model_path.is_file():
            raise FileNotFoundError(f"GovernanceKit model not found: {self.model_path}")

        try:
            self.request_timeout = float(
                required_setting("GOVERNANCEKIT_REQUEST_TIMEOUT_SECONDS")
            )
        except ValueError as error:
            raise ValueError(
                "GOVERNANCEKIT_REQUEST_TIMEOUT_SECONDS must be a positive number"
            ) from error
        if self.request_timeout <= 0:
            raise ValueError(
                "GOVERNANCEKIT_REQUEST_TIMEOUT_SECONDS must be a positive number"
            )

    # Needs to return diagnostics. Verify input. Should not do anything lasting
    def validate(self, config: dict[str, Any]) -> list[dict[str, str]]:
        return []

    # Tool call is attempted. Call the engine REST API and see if its allowed to proceed.
    # Return None for enabling and str for not enabling.
    def check_legality(self, action_name: str, args: nemo_relay.Json) -> str | None:
        # Begin the call

        response = requests.post(
            f"{self.base_url}/traces/{self.trace_id}/check",
            headers={"Authorization": f"Bearer {self.agent_token}"},
            json={"activity": action_name, "payload": args},
            timeout=self.request_timeout,
        )
        response.raise_for_status()

        data = response.json()
        if data["decision"] == "allowed":
            response = requests.post(
                f"{self.base_url}/traces/{self.trace_id}/activities",
                headers={"Authorization": f"Bearer {self.agent_token}"},
                json={"activity": action_name, "payload": args},
                timeout=self.request_timeout,
            )
            data = response.json()
            approval_id = data["instance_id"]
            response.raise_for_status()

            # Should probably be verified that it actually finished succesfuly if it was a real tool call but now that it is
            # just a dummy we know it always fine.
            # Finishes the tool call. Will now be recoreded in log
            response = requests.post(
                f"{self.base_url}/traces/{self.trace_id}/activities/{approval_id}/finish",
                headers={"Authorization": f"Bearer {self.agent_token}"},
                json={"status": "completed"},
                timeout=self.request_timeout,
            )
            response.raise_for_status()
            return None
        elif data["decision"] == "denied":
            return "denied"
        elif data["decision"] == "wait":
            return "wait"
        return "unexpected error"

    # Receives the plugin context. Install the (Conditional execution function) in our  case check legality
    def register(
        self, config: dict[str, Any], context: nemo_relay.plugin.PluginContext
    ) -> None:
        self.registry = MonitorRegistry()
        response = requests.post(
            f"{self.base_url}/token",
            data={
                "username": self.admin_username,
                "password": self.admin_password,
            },
            timeout=self.request_timeout,
        )
        response.raise_for_status()
        self.admin_token = response.json()["access_token"]

        # Registers the model I.e. the ruleset that our guardrail will check against
        with self.model_path.open(encoding="utf-8") as f:
            decl = f.read()

        response = requests.post(
            f"{self.base_url}/models",
            headers={"Authorization": f"Bearer {self.admin_token}"},
            json={"decl": decl},
            timeout=self.request_timeout,
        )
        response.raise_for_status()
        model_id = response.json()["model_id"]

        # Starting by making it so that all tool calls are seen as coming from same agent on one trace.
        # This can and should be fixed later.

        # Registers a single agent and gets its token
        registration = requests.post(
            f"{self.base_url}/agents",
            headers={"Authorization": f"Bearer {self.admin_token}"},
            json={"agent_name": self.agent_name},
            timeout=self.request_timeout,
        )
        registration.raise_for_status()

        agent_id = registration.json()["agent_info"]["agent_id"]
        agent_pass = registration.json()["secret"]

        agent_login = requests.post(
            f"{self.base_url}/token",
            data={"username": agent_id, "password": agent_pass},
            timeout=self.request_timeout,
        )
        agent_login.raise_for_status()

        agent_token = agent_login.json()["access_token"]
        self.agent_token = agent_token

        response = requests.post(
            f"{self.base_url}/traces",
            headers={"Authorization": f"Bearer {agent_token}"},
            json={"model_id": model_id},
            timeout=self.request_timeout,
        )
        response.raise_for_status()

        trace_id = response.json()["trace_id"]
        self.trace_id = trace_id

        # https://docs.nvidia.com/nemo/relay/latest/reference/api/rust-library-reference/nemo-relay/api/registry/enum-runtimeregistrationkind
        context.register_tool_conditional_execution_guardrail(
            name="policy_checker_plugin", priority=0, callback=self.check_legality
        )
