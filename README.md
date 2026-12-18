# Log-Based governance of genai agent systems

This is a project for the course "it-projekt och organisation" at Umeå university HT26 (Work in progress).

## Purpose

This project is a [NeMo Relay](https://docs.nvidia.com/nemo/relay/) plugin that sits between AI agents and the tools
they call. Every tool call passes through the plugin. Before the tool runs, the
plugin asks whether the action is allowed, blocks it if it isn't, and afterwards
reports whether it completed or failed.

The governance logic itself comes from
[GovernanceKit](https://github.com/filipnaudot/governancekit), included as a
Git submodule. GovernanceKit holds the rules and a trace of everything that has
happened in each case, and decides whether an action may run now, given what
came before. For example, the rules require identity verification before an
agent can view an account.

GovernanceKit on its own only answers whether an action is allowed. Something
has to ask it before every action and stop the action when the answer is no.
That is what the plugin does. It is an easy-to-use interface to GovernanceKit
for NeMo Relay, the layer that runs the agents' tool calls. Building on NeMo
Relay gives four things.

- Every tool call is checked. The check happens where the tool runs, so an
  agent cannot forget or skip it.
- Agents need no changes. Enabling the plugin is enough, and the agent code
  never calls GovernanceKit itself.
- NeMo Relay already knows which agent is acting and which case it works on.
  The plugin turns this into GovernanceKit agents and traces.
- The plugin sees the real outcome of each tool call. Only tool calls that
  completed count towards the rules.

Agent scopes nested inside the same outer scope share a trace. An agent scope
that is not nested in anything gets a trace of its own (Will be changed in the future most likely).

## Use the plugin in your own application

Your application needs four things for the plugin to govern it.

1. Tools are run through NeMo Relay with nemo_relay.tools.execute. A tool
   called any other way never reaches the plugin.
2. Each agent runs inside an agent scope. The scope's name becomes the agent's
   name in GovernanceKit.
3. Agents that work on the same case run inside one outer scope for that
   case, for example a ticket. They then share a trace.
4. Agents that run at the same time are each started as their own asyncio
   task with nemo_relay.fork_asyncio_context(). Without it the tasks share one
   scope stack, and a tool call can be credited to the wrong agent without
   any error. See as_agent in [src/main.py](src/main.py) for how to start
   agents this way.

Then register the plugin and start it with [plugin.toml](plugin.toml) before
your agents run. The settings are read from .env (see
[Configuration](#configuration)).

```python
import asyncio

import nemo_relay
import nemo_relay.plugin

from plugin import PolicyViolation, policy_checker_plugin


async def view_account(args) -> nemo_relay.ToolExecutionResult:
    return nemo_relay.ToolExecutionResult({"balance": 1200})  # your real tool


async def main() -> None:
    nemo_relay.plugin.register("policy_checker_plugin", policy_checker_plugin())
    config = nemo_relay.plugin.PluginConfig()
    nemo_relay.plugin.validate(config, "plugin.toml")
    activation = await nemo_relay.plugin.initialize(config, "plugin.toml")
    try:
        with nemo_relay.scope.scope("ticket-42", nemo_relay.ScopeType.Custom):
            with nemo_relay.scope.scope("anna", nemo_relay.ScopeType.Agent) as anna:
                try:
                    await nemo_relay.tools.execute(
                        "view_account", {}, view_account, handle=anna
                    )
                except PolicyViolation as denied:
                    print(denied)  # the tool did not run
        # Delivers the last scope events, so the last trace is ended
        await nemo_relay.subscribers.flush_async()
    finally:
        await activation.close()


asyncio.run(main())
```

With the default rules this call is denied, because Anna has not verified the
customer's identity first. A denied or timed-out call raises PolicyViolation
and the tool never runs. If the tool itself fails, its own error is raised as
usual. See [src/main.py](src/main.py) for a complete example with several
agents and cases.

The plugin is not an installable package yet, so for now your application has
to be placed in the src folder, next to plugin.py. If your file is called
my_app.py, run it from the project root like this:

```bash
.venv/bin/python src/my_app.py
```

## Architecture

See [ARCHITECTURE.md](ARCHITECTURE.md) for how the plugin works and how the
code is organised.

## Configuration

The plugin is configured in .env (see .env.example). The demo has no
settings of its own.

| Setting | Required | Default | Description |
|---|---|---|---|
| `GOVERNANCEKIT_BASE_URL` | yes | | Address of the GovernanceKit server |
| `GK_ADMIN_SECRET` | yes | | Admin password, read by both the plugin and the server |
| `GOVERNANCEKIT_MODEL_PATH` | no | `dependencies/governancekit/scenarios/mp.decl` | The rules to enforce |
| `GOVERNANCEKIT_ADMIN_USERNAME` | no | `admin` | |
| `GOVERNANCEKIT_REQUEST_TIMEOUT_SECONDS` | no | `10` | |

The defaults are in src/config.py.

The demo is written for the support-ticket model mp.decl and always uses it,
even if GOVERNANCEKIT_MODEL_PATH points to another model. To govern a
different process, set GOVERNANCEKIT_MODEL_PATH in your own application.

## Run the demo

The demo shows the plugin at work with simulated agents and placeholder tools.
It has three parts, from one agent on its own trace to several agents working on
several tickets at the same time.

The demo requires Python 3.11 or newer and, optionally, Docker. It uses two
terminals, one for the GovernanceKit service and one for the demo. Run the
commands from the project root.

Set up the project:

```bash
git submodule update --init --recursive # To download the submodule
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
cp .env.example .env
```

Set a password in GK_ADMIN_SECRET in .env. Both the plugin and the
GovernanceKit server read it from there, so it is set in one place.

In a second terminal, start the GovernanceKit service from the project root:

```bash
docker compose up --build
```

Without Docker, start it with uvicorn instead, giving it the same .env:

```bash
.venv/bin/python -m pip install -e "dependencies/governancekit[server]"
.venv/bin/python -m uvicorn governancekit.server.main:app --port 8000 --env-file .env
```

Once the service is running, return to the first terminal and start the demo:

```bash
.venv/bin/python src/main.py
```

It asks which demo to run. To skip the question, give the numbers of the demos
you want to run, for example `src/main.py 1 3`.

With Docker, you can also follow the demo live in GovernanceKit's frontend.
Open http://localhost:3000, log in as admin with the password from
GK_ADMIN_SECRET, and open the Monitors tab. (Without Docker there is no
frontend)

The demo prints what was allowed, blocked and waited for, and whether each trace
followed the rules. 

## Tests

The tests start their own GovernanceKit server and run the plugin against it,
so you don't need Docker, a running server or a .env file.

```bash
.venv/bin/python -m pip install -r requirements-dev.txt
.venv/bin/python -m pytest
```

tests/test_plugin.py checks what the plugin allows, blocks and waits for, and
how cases, agents and traces fit together. tests/test_config.py checks the
settings. tests/scenario.py has small helpers for writing new scenarios.
