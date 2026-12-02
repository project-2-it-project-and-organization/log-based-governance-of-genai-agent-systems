import asyncio

import nemo_relay
import nemo_relay.plugin

from config import project_path_setting, required_setting
from plugin import policy_checker_plugin

# Executes two tool calls described in governancekit model. view account which should fail.
# And verify identity which should succeed. These are the first two calls in the scenario listed in governancekit/scenarios/demo.sh

# All tools are dummy


# Tool verify_identity
async def verify_identity(args) -> nemo_relay.ToolExecutionResult:
    print("Verifying identity!")
    return nemo_relay.ToolExecutionResult({"status": "ok"})


# Tool view_account
async def view_account() -> nemo_relay.ToolExecutionResult:
    print("Viewing the account!")
    return nemo_relay.ToolExecutionResult({"status": "ok"})


async def main() -> None:
    plugin_config_path = project_path_setting("NEMO_RELAY_CONFIG_PATH")
    if not plugin_config_path.is_file():
        raise FileNotFoundError(f"NeMo Relay config not found: {plugin_config_path}")
    scope_name = required_setting("NEMO_RELAY_SCOPE_NAME")
    identity_method = required_setting("DEMO_IDENTITY_METHOD")
    guardrail_plugin = policy_checker_plugin()

    nemo_relay.plugin.register("policy_checker_plugin", guardrail_plugin)
    config = nemo_relay.plugin.PluginConfig()
    nemo_relay.plugin.validate(config, str(plugin_config_path))
    # Runs the register function in the plugin.
    activation = await nemo_relay.plugin.initialize(config, str(plugin_config_path))
    try:
        # creates a scope called demo-agent. This acts as the closest thing to an agent in this loop
        with nemo_relay.scope.scope(scope_name, nemo_relay.ScopeType.Agent) as handle:
            try:
                await nemo_relay.tools.execute(
                    "view_account", {}, view_account, handle=handle
                )
            except RuntimeError as e:
                print(f"RUNTIME ERROR for tool call 1: {e}")
            try:
                await nemo_relay.tools.execute(
                    "verify_identity",
                    {"method": identity_method},
                    verify_identity,
                    handle=handle,
                )
            except RuntimeError as e:
                print(f"RUNTIME ERROR for tool call 2: {e}")

            await nemo_relay.subscribers.flush_async()
    # Close the plugin
    finally:
        await activation.close()


asyncio.run(main())
