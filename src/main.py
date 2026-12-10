import asyncio
import contextvars
import logging
import os
import sys

import nemo_relay
import nemo_relay.plugin

from config import PROJECT_ROOT, project_path_setting
from plugin import policy_checker_plugin

# Runs tool calls against the support-ticket model in
# governancekit/scenarios/mp.decl and prints what the governance plugin decided.
# All tools are dummies.
#
#   python src/main.py          asks which demos to run (see DEMOS below)
#   python src/main.py 2 4      runs demo 2 and demo 4 without asking

logging.basicConfig(
    level=logging.INFO, format="  [governance] %(message)s", stream=sys.stdout
)

# The case (ticket) the current task works on. Only used to show it in the
# output, so you can tell the tickets apart when they run at the same time.
current_case = contextvars.ContextVar("current_case", default="")

# The demo's own fixed values. They are not settings: the demo is written for
# one model, and only the plugin's settings (see config.py) go in .env.


# The model the demo is written for: its tools, arguments and expected outcomes
# all come from it. The demo always uses it, whatever GOVERNANCEKIT_MODEL_PATH says.
DEMO_MODEL = "dependencies/governancekit/scenarios/mp.decl"
# How NeMo Relay activates the plugin
PLUGIN_TOML = PROJECT_ROOT / "plugin.toml"
# The agent scope of demo 1, which isn't nested in a case
DEMO_AGENT_NAME = "demo-agent"
# How the demo agents verify the customer. BankID meets the model's rule, so
# the demo's "should be allowed" steps are allowed.
IDENTITY_METHOD = "bankid"


# A dummy tool that takes `seconds` to run, so other calls can happen meanwhile
def dummy_tool(seconds: float = 0.0):
    async def run(args) -> nemo_relay.ToolExecutionResult:
        await asyncio.sleep(seconds)
        return nemo_relay.ToolExecutionResult({"status": "ok"})

    return run


# A tool that crashes, to show that a failed tool isn't counted
async def broken_tool(args) -> nemo_relay.ToolExecutionResult:
    raise ConnectionError("ticket system unreachable")


# Makes one tool call as the agent of scope `handle` and prints the outcome.
# nemo_relay.tools.execute is what makes the plugin check the call.
async def call(handle, tool: str, args, fn=None) -> None:
    who = f"[{current_case.get()}] {handle.name}" if current_case.get() else handle.name
    try:
        await nemo_relay.tools.execute(tool, args, fn or dummy_tool(), handle=handle)
        print(f"  {who}: {tool} {args} -> done")
    except RuntimeError as e:
        print(f"  {who}: BLOCKED: {e}")
    except ConnectionError as e:
        print(f"  {who}: TOOL FAILED: {type(e).__name__}: {e}")


# Runs `work(handle)` inside an agent scope called `name`, as its own asyncio
# task. The forked context gives the task its own scope stack, so several
# agents can run at the same time; it still sees the scope it was started in
# (the case) as its parent.
def as_agent(name: str, work) -> asyncio.Task:
    async def run() -> None:
        with nemo_relay.scope.scope(name, nemo_relay.ScopeType.Agent) as handle:
            await work(handle)

    return asyncio.create_task(run(), context=nemo_relay.fork_asyncio_context())


# Runs `work()` inside a case scope called `name`, as its own asyncio task.
# Every case gets its own trace; with tasks, several cases run at the same time.
def as_case(name: str, work) -> asyncio.Task:
    async def run() -> None:
        current_case.set(name)
        with nemo_relay.scope.scope(name, nemo_relay.ScopeType.Custom):
            await work()

    return asyncio.create_task(run(), context=nemo_relay.fork_asyncio_context())


async def one_agent_one_trace(scope_name: str, identity_method: str) -> None:
    print("\n=== 1. One agent on one trace ===")
    # An agent scope that isn't nested in a case gets a trace of its own
    with nemo_relay.scope.scope(scope_name, nemo_relay.ScopeType.Agent) as h:
        print("\n1a. view_account before verifying identity (should be denied)")
        await call(h, "view_account", {})

        print("\n1b. Misspelled tool not in the model (should be denied)")
        await call(h, "verify_idendity", {"method": "bankid"})

        print("\n1c. verify_identity, and view_account while it is still running")
        print("    (view_account should wait, then be allowed once it finishes)")

        async def view_account_shortly_after() -> None:
            await asyncio.sleep(0.2)
            await call(h, "view_account", {})

        await asyncio.gather(
            call(h, "verify_identity", {"method": identity_method}, dummy_tool(1)),
            view_account_shortly_after(),
        )

        print("\n1d. close_ticket whose tool crashes (recorded as failed)")
        await call(h, "close_ticket", {"status": "resolved"}, broken_tool)
    print("\n1e. The scope has ended: the trace ends with a violation,")
    print("    because no close_ticket completed")


async def two_agents_one_trace(identity_method: str) -> None:
    print("\n=== 2. Two agents on one trace: ticket-1 ===")
    with nemo_relay.scope.scope("ticket-1", nemo_relay.ScopeType.Custom):
        print("\n2a. Anna verifies the customer; Erik views the account meanwhile")
        print("    (Erik should wait until Anna's verification has finished)")

        async def anna_verifies(h) -> None:
            await call(h, "verify_identity", {"method": identity_method}, dummy_tool(1))

        async def erik_views(h) -> None:
            await asyncio.sleep(0.2)  # Anna's verification has begun, not finished
            await call(h, "view_account", {})

        await asyncio.gather(
            as_agent("anna", anna_verifies), as_agent("erik", erik_views)
        )

        print("\n2b. Erik closes the ticket as resolved")

        async def erik_closes(h) -> None:
            await call(h, "close_ticket", {"status": "resolved"})

        await as_agent("erik", erik_closes)
    print("\n2c. The ticket-1 scope has ended, so its trace is ended")


async def three_agents_one_trace(identity_method: str) -> None:
    print("\n=== 3. Three agents on one trace: ticket-42 ===")
    # Every agent scope inside the ticket-42 scope works on the same trace
    with nemo_relay.scope.scope("ticket-42", nemo_relay.ScopeType.Custom):
        print("\n3a. Anna verifies the customer and views the account (allowed)")

        async def anna_verifies(h) -> None:
            await call(h, "verify_identity", {"method": identity_method})
            await call(h, "view_account", {})

        await as_agent("anna", anna_verifies)

        print("\n3b. Anna issues a refund of 20000 without approval (denied)")

        async def anna_refunds(h) -> None:
            await call(h, "issue_refund", {"amount": 20000, "resource": "anna"})

        await as_agent("anna", anna_refunds)

        print("\n3c. Erik and Sara join the ticket and look at the account")

        async def opens_ticket(h) -> None:
            await call(h, "view_account", {})

        await asyncio.gather(
            as_agent("erik", opens_ticket), as_agent("sara", opens_ticket)
        )

        print("\n3d. At the same time: Erik (supervisor) approves, Sara issues it")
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

        print("\n3e. Anna closes the ticket as resolved")

        async def anna_closes(h) -> None:
            await call(h, "close_ticket", {"status": "resolved"})

        await as_agent("anna", anna_closes)
    print("\n3f. The ticket-42 scope has ended, so its trace is ended")


async def three_agents_two_traces(identity_method: str) -> None:
    print("\n=== 4. Three agents on two traces at the same time ===")
    print("    ticket-7: Anna and Erik.  ticket-8: Anna and Sara.")
    print("    Anna works on both tickets at once. The tickets don't share")
    print("    anything: a verification on ticket-7 doesn't count on ticket-8.")

    async def ticket_7() -> None:
        async def anna_verifies(h) -> None:
            await call(h, "verify_identity", {"method": identity_method}, dummy_tool(1))

        async def erik_finishes(h) -> None:
            # Slow, so ticket-7 is still open while ticket-8 is worked on
            await call(h, "view_account", {}, dummy_tool(1.5))
            await call(h, "close_ticket", {"status": "resolved"})

        await as_agent("anna", anna_verifies)
        await as_agent("erik", erik_finishes)

    async def ticket_8() -> None:
        async def sara_views_too_early(h) -> None:
            # Denied: Anna's verification on ticket-7 doesn't count here
            await call(h, "view_account", {})

        async def anna_verifies(h) -> None:
            await call(h, "verify_identity", {"method": identity_method})

        async def sara_finishes(h) -> None:
            await call(h, "view_account", {})
            await call(h, "close_ticket", {"status": "resolved"})

        await asyncio.sleep(1.2)  # start once ticket-7's verification is done
        await as_agent("sara", sara_views_too_early)
        await as_agent("anna", anna_verifies)
        await as_agent("sara", sara_finishes)

    await asyncio.gather(as_case("ticket-7", ticket_7), as_case("ticket-8", ticket_8))
    print("\n4. Both ticket scopes have ended, so both traces are ended")


async def multi_agent_script(governance: policy_checker_plugin) -> None:
    print("\n=== 5. governancekit's multi_agent.sh, through the plugin ===")
    print("    One refund ticket with Anna, Erik (supervisor) and Sara. The case is")
    print("    restricted: only agents the admin has added may work on it.")
    governance.restrict_case("ticket-100")
    with nemo_relay.scope.scope("ticket-100", nemo_relay.ScopeType.Custom):
        print(
            "\n5a. Anna starts the trace. A password is not enough to view the account"
        )

        async def anna_uses_password(h) -> None:
            await call(h, "verify_identity", {"method": "password"})
            await call(h, "view_account", {})

        await as_agent("anna", anna_uses_password)

        print("\n5b. Anna identifies the customer with BankID and views the account")

        async def anna_uses_bankid(h) -> None:
            await call(h, "verify_identity", {"method": "bankid"})
            await call(h, "view_account", {})

        await as_agent("anna", anna_uses_bankid)

        print("\n5c. Anna tries to issue a refund of 20000 without an approval")

        async def anna_refunds(h) -> None:
            await call(h, "issue_refund", {"amount": 20000, "resource": "anna"})

        await as_agent("anna", anna_refunds)

        print("\n5d. Anna approves the refund herself, but she is not a supervisor")

        async def anna_approves(h) -> None:
            approval = {"amount": 20000, "approver_role": "agent", "resource": "anna"}
            await call(h, "approve_refund", approval)
            await call(h, "issue_refund", {"amount": 20000, "resource": "anna"})

        await as_agent("anna", anna_approves)

        print("\n5e. Sara tries to issue the refund before the admin has added her")

        async def sara_refunds(h) -> None:
            await call(h, "issue_refund", {"amount": 20000, "resource": "sara"})

        await as_agent("sara", sara_refunds)

        print("\n5f. Admin adds Erik (supervisor) and Sara to the trace")
        await governance.add_agent("ticket-100", "erik")
        await governance.add_agent("ticket-100", "sara")

        print(
            "\n5g. At the same time: Erik approves the refund, Sara tries to issue it"
        )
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

        print("\n5h. Anna closes the ticket as resolved")

        async def anna_closes(h) -> None:
            await call(h, "close_ticket", {"status": "resolved"})

        await as_agent("anna", anna_closes)
    print("\n5i. The ticket-100 scope has ended, so its trace is ended (conformant)")


async def multi_trace_script(governance: policy_checker_plugin) -> None:
    print("\n=== 6. governancekit's multi_trace.sh, through the plugin ===")
    print("    Three refund tickets at the same time, each restricted to the")
    print("    agents the admin added. Erik is the supervisor on all three.")
    print("    A: Anna and Erik follow the rules: conformant.")
    print("    B: Erik approves, then may not issue it himself; the approved")
    print("       refund is never issued: violated when the trace ends.")
    print("    C: Erik approves 30000, Sara issues 25000: allowed when it")
    print("       begins, but violated when the trace ends.")

    print("\n6a. Admin sets up who may work on which ticket")
    for ticket, helpers in {
        "ticket-A": ["erik"],
        "ticket-B": ["erik"],
        "ticket-C": ["sara", "erik"],
    }.items():
        governance.restrict_case(ticket)
        for helper in helpers:
            await governance.add_agent(ticket, helper)

    def acts(*steps):
        # An agent's work: the tool calls `steps`, as (tool, args) pairs. Each
        # tool takes 0.5s (like ACT_SECONDS in the script), so the tickets overlap
        async def work(h) -> None:
            for tool, args in steps:
                await call(h, tool, args, dummy_tool(0.5))

        return work

    supervisor = {"approver_role": "supervisor", "resource": "erik"}

    async def ticket_a() -> None:
        await as_agent(
            "anna",
            acts(("verify_identity", {"method": "sms"}), ("view_account", {})),
        )
        await as_agent(
            "erik", acts(("approve_refund", {"amount": 15000, **supervisor}))
        )
        await as_agent(
            "anna",
            acts(
                ("issue_refund", {"amount": 15000, "resource": "anna"}),
                ("close_ticket", {"status": "resolved"}),
            ),
        )

    async def ticket_b() -> None:
        await as_agent(
            "sara",
            acts(("verify_identity", {"method": "bankid"}), ("view_account", {})),
        )
        await as_agent(
            "erik",
            acts(
                ("approve_refund", {"amount": 20000, **supervisor}),
                ("issue_refund", {"amount": 20000, "resource": "erik"}),
            ),
        )
        await as_agent("sara", acts(("close_ticket", {"status": "resolved"})))

    async def ticket_c() -> None:
        await as_agent("anna", acts(("verify_identity", {"method": "bankid"})))
        await as_agent("sara", acts(("view_account", {})))
        await as_agent(
            "erik", acts(("approve_refund", {"amount": 30000, **supervisor}))
        )
        await as_agent(
            "sara", acts(("issue_refund", {"amount": 25000, "resource": "sara"}))
        )
        await as_agent("anna", acts(("close_ticket", {"status": "resolved"})))

    async def after(seconds: float, ticket) -> None:
        await asyncio.sleep(seconds)
        await ticket()

    print("\n6b. The three tickets are worked on at the same time")
    await asyncio.gather(
        as_case("ticket-A", ticket_a),
        as_case("ticket-B", lambda: after(0.3, ticket_b)),
        as_case("ticket-C", lambda: after(0.6, ticket_c)),
    )
    print("\n6c. All three ticket scopes have ended, so their traces are ended")


# Makes the plugin use the demo's model, and says so if .env names another one
def use_demo_model() -> None:
    demo_model = (PROJECT_ROOT / DEMO_MODEL).resolve()
    if os.environ.get("GOVERNANCEKIT_MODEL_PATH"):
        configured = project_path_setting("GOVERNANCEKIT_MODEL_PATH").resolve()
        if configured != demo_model:
            print(
                f"Note: GOVERNANCEKIT_MODEL_PATH is {configured}, but the demo is "
                f"written for {DEMO_MODEL} and uses that instead."
            )
    os.environ["GOVERNANCEKIT_MODEL_PATH"] = str(demo_model)


async def main(demos: set[str]) -> None:
    plugin_config_path = PLUGIN_TOML
    if not plugin_config_path.is_file():
        raise FileNotFoundError(f"NeMo Relay config not found: {plugin_config_path}")
    use_demo_model()
    scope_name = DEMO_AGENT_NAME
    identity_method = IDENTITY_METHOD

    # Kept in a variable, so demos 5 and 6 can act as admin through it
    governance = policy_checker_plugin()
    nemo_relay.plugin.register("policy_checker_plugin", governance)
    config = nemo_relay.plugin.PluginConfig()
    nemo_relay.plugin.validate(config, str(plugin_config_path))
    # Runs the register function in the plugin.
    activation = await nemo_relay.plugin.initialize(config, str(plugin_config_path))
    try:
        if "1" in demos:
            await one_agent_one_trace(scope_name, identity_method)
        if "2" in demos:
            await two_agents_one_trace(identity_method)
        if "3" in demos:
            await three_agents_one_trace(identity_method)
        if "4" in demos:
            await three_agents_two_traces(identity_method)
        if "5" in demos:
            await multi_agent_script(governance)
        if "6" in demos:
            await multi_trace_script(governance)
        # Delivers the last scope events, so the last traces are ended
        await nemo_relay.subscribers.flush_async()
    # Close the plugin
    finally:
        await activation.close()


# The demos, by number, as the menu lists them
DEMOS = {
    "1": "One agent on one trace",
    "2": "Two agents on one trace",
    "3": "Three agents on one trace",
    "4": "Three agents on two traces, at the same time",
    "5": "governancekit's multi_agent.sh, through the plugin",
    "6": "governancekit's multi_trace.sh, through the plugin",
}


# Lists the demos and asks which to run, until the answer is valid
def ask_for_demos() -> set[str]:
    print("Demos:")
    for number, title in DEMOS.items():
        print(f"  {number}. {title}")
    while True:
        try:
            answer = input(
                "\nWhich demo? A number, several (e.g. 2 4), Enter for all, q to quit: "
            )
        except EOFError:  # input closed, e.g. Ctrl+D
            sys.exit(0)
        answer = answer.strip().lower()
        if answer in ("q", "quit"):
            sys.exit(0)
        if not answer:
            return set(DEMOS)
        chosen = set(answer.replace(",", " ").split())
        unknown = chosen - DEMOS.keys()
        if not unknown:
            return chosen
        print(f"No demo {', '.join(sorted(unknown))}: choose from 1 to {len(DEMOS)}")


if __name__ == "__main__":
    if sys.argv[1:]:
        # Demos given on the command line, e.g. "python src/main.py 2 4"
        chosen = set(sys.argv[1:])
        unknown = chosen - DEMOS.keys()
        if unknown:
            sys.exit(f"Unknown demo {', '.join(sorted(unknown))}: choose from 1 to 6")
    elif sys.stdin.isatty():
        chosen = ask_for_demos()
    else:
        # Not run from a terminal (e.g. piped): run them all, without asking
        chosen = set(DEMOS)
    asyncio.run(main(chosen))
