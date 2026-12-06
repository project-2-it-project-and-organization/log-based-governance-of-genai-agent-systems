import asyncio
import logging
import sys

import nemo_relay
import nemo_relay.plugin

from config import project_path_setting, required_setting
from plugin import policy_checker_plugin

# Runs tool calls against the support-ticket model in
# governancekit/scenarios/mp.decl and prints what the governance plugin decided.
# All tools are dummies.

logging.basicConfig(
    level=logging.INFO, format="  [governance] %(message)s", stream=sys.stdout
)


# A dummy tool that takes `seconds` to run, so other calls can happen meanwhile
def dummy_tool(seconds: float = 0.0):
    async def run(args) -> nemo_relay.ToolExecutionResult:
        await asyncio.sleep(seconds)
        return nemo_relay.ToolExecutionResult({"status": "ok"})

    return run


# A tool that crashes, to show that a failed tool isn't counted
async def broken_tool(args) -> nemo_relay.ToolExecutionResult:
    raise ConnectionError("ticket system unreachable")


# Makes one tool call as the agent of scope `handle` and prints the outcome
async def call(handle, tool: str, args, fn=None) -> None:
    try:
        await nemo_relay.tools.execute(tool, args, fn or dummy_tool(), handle=handle)
        print(f"  {handle.name}: {tool} {args} -> done")
    except RuntimeError as e:
        print(f"  {handle.name}: BLOCKED: {e}")
    except ConnectionError as e:
        print(f"  {handle.name}: TOOL FAILED: {type(e).__name__}: {e}")


# Runs `work(handle)` inside an agent scope called `name`, as its own asyncio
# task. The forked context gives the task its own scope stack, so several
# agents can run at the same time; it still sees the scope it was started in
# (the case) as its parent.
def as_agent(name: str, work):
    async def run() -> None:
        with nemo_relay.scope.scope(name, nemo_relay.ScopeType.Agent) as handle:
            await work(handle)

    return asyncio.create_task(run(), context=nemo_relay.fork_asyncio_context())


async def single_agent_demo(scope_name: str, identity_method: str) -> None:
    print("\n=== A. One agent on its own trace ===")
    # An agent scope that isn't nested in a case gets a trace of its own
    with nemo_relay.scope.scope(scope_name, nemo_relay.ScopeType.Agent) as h:
        print("\nA1. view_account before verifying identity (should be denied)")
        await call(h, "view_account", {})

        print("\nA2. Misspelled tool not in the model (should be denied)")
        await call(h, "verify_idendity", {"method": "bankid"})

        print("\nA3. verify_identity, and view_account while it is still running")
        print("    (view_account should wait, then be allowed once it finishes)")

        async def view_account_shortly_after() -> None:
            await asyncio.sleep(0.2)
            await call(h, "view_account", {})

        await asyncio.gather(
            call(h, "verify_identity", {"method": identity_method}, dummy_tool(1)),
            view_account_shortly_after(),
        )

        print("\nA4. close_ticket whose tool crashes (recorded as failed)")
        await call(h, "close_ticket", {"status": "resolved"}, broken_tool)


async def multi_agent_demo(identity_method: str) -> None:
    print("\n=== B. Three agents on one trace: ticket-42 ===")
    # Every agent scope inside the ticket-42 scope works on the same trace
    with nemo_relay.scope.scope("ticket-42", nemo_relay.ScopeType.Custom):
        print("\nB1. Anna verifies the customer and views the account (allowed)")

        async def anna_verifies(h) -> None:
            await call(h, "verify_identity", {"method": identity_method})
            await call(h, "view_account", {})

        await as_agent("anna", anna_verifies)

        print("\nB2. Anna issues a refund of 20000 without approval (denied)")

        async def anna_refunds(h) -> None:
            await call(h, "issue_refund", {"amount": 20000, "resource": "anna"})

        await as_agent("anna", anna_refunds)

        print("\nB3. Erik and Sara join the ticket and look at the account")

        async def opens_ticket(h) -> None:
            await call(h, "view_account", {})

        await asyncio.gather(
            as_agent("erik", opens_ticket), as_agent("sara", opens_ticket)
        )

        print("\nB4. At the same time: Erik (supervisor) approves, Sara issues it")
        print("    (Sara should wait until Erik's approval has finished)")

        async def erik_approves(h) -> None:
            approval = {"amount": 20000, "approver_role": "supervisor"}
            approval["resource"] = "erik"
            await call(h, "approve_refund", approval, dummy_tool(1))

        async def sara_issues(h) -> None:
            await asyncio.sleep(0.2)  # Erik's approval has begun, not finished
            await call(h, "issue_refund", {"amount": 20000, "resource": "sara"})

        await asyncio.gather(
            as_agent("erik", erik_approves), as_agent("sara", sara_issues)
        )

        print("\nB5. Anna closes the ticket as resolved")

        async def anna_closes(h) -> None:
            await call(h, "close_ticket", {"status": "resolved"})

        await as_agent("anna", anna_closes)
    print("\nB6. The ticket-42 scope has ended, so its trace is ended")


async def main() -> None:
    plugin_config_path = project_path_setting("NEMO_RELAY_CONFIG_PATH")
    if not plugin_config_path.is_file():
        raise FileNotFoundError(f"NeMo Relay config not found: {plugin_config_path}")
    scope_name = required_setting("NEMO_RELAY_SCOPE_NAME")
    identity_method = required_setting("DEMO_IDENTITY_METHOD")

    nemo_relay.plugin.register("policy_checker_plugin", policy_checker_plugin())
    config = nemo_relay.plugin.PluginConfig()
    nemo_relay.plugin.validate(config, str(plugin_config_path))
    # Runs the register function in the plugin.
    activation = await nemo_relay.plugin.initialize(config, str(plugin_config_path))
    try:
        await single_agent_demo(scope_name, identity_method)
        await multi_agent_demo(identity_method)
        await nemo_relay.subscribers.flush_async()
    # Close the plugin
    finally:
        await activation.close()


asyncio.run(main())
