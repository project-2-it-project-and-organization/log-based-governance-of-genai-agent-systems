# Log-Based governance of genai agent systems

This is a project for the course "it-projekt och organisation" at Umeå university HT26 (Work in progress).

## Purpose

This project is a NeMo Relay plugin that sits between AI agents and the tools
they call. Every tool call passes through the plugin. Before the tool runs, the
plugin asks whether the action is allowed, blocks it if it isn't, and afterwards
reports whether it completed or failed.

The governance logic itself comes from
[GovernanceKit](https://github.com/filipnaudot/governancekit), included as a
Git submodule. GovernanceKit holds the rules and a trace of everything that has
happened in each case, and decides whether an action may run now, given what
came before. For example, the rules require identity verification before an
agent can view an account.

The plugin is an easy-to-use interface to GovernanceKit. It lets NeMo Relay
tool calls be checked by the GovernanceKit engine without the agent calling
GovernanceKit's API itself. Any agent that runs on NeMo Relay gets
GovernanceKit's rules applied to its tool calls, just by enabling the plugin.
The demo shows this with simulated agents and placeholder tools.

The demo has six parts, from one agent on its own trace to several agents
working on several tickets at the same time. When it starts, it asks which
demo to run. To directly run the programs without the programs give a bracket of the tools clal you want to run i.e. `src/main.py 2 4`.

Agent scopes nested inside the same outer scope share a trace. An agent scope
that is not nested in anything gets a trace of its own (Will be changed in the future most likely).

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
