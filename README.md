# Log-Based governance of genai agent systems

This is a project for the course "it-projekt och organisation" at Umeå university HT26.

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

The plugin connects the two: any agent that runs on NeMo Relay gets
GovernanceKit's rules applied to its tool calls, just by enabling the plugin.
The demo shows this with simulated agents and placeholder tools.

The demo has six parts, from one agent on its own trace to several agents
working on several tickets at the same time. When it starts, it asks which
demo to run. To skip the question, give the numbers: `src/main.py 2 4`.

Agent scopes nested inside the same outer scope share a trace. An agent scope
that is not nested in anything gets a trace of its own (Will be changed in the future most likely).

## Project layout

```text
src/
  main.py       demo entry point
  plugin.py     GovernanceKit policy plugin
  config.py     environment and project-path settings
dependencies/
  governancekit/ GovernanceKit service (Git submodule)
compose.yaml    runs GovernanceKit with this project's .env
tests/          project tests
```

## Configuration

The settings in `.env` are the plugin's: what any application needs to use
it. The demo adds no settings of its own.

**Plugin**, in `.env` (see `.env.example`):

| Setting | Required | Default |
|---|---|---|
| `GOVERNANCEKIT_BASE_URL` | yes | |
| `GK_ADMIN_SECRET` | yes: the server's admin password, read by both the plugin and the server | |
| `GOVERNANCEKIT_MODEL_PATH` | no: the rules to enforce | `dependencies/governancekit/scenarios/mp.decl` |
| `GOVERNANCEKIT_ADMIN_USERNAME` | no | `admin` |
| `GOVERNANCEKIT_REQUEST_TIMEOUT_SECONDS` | no | `10` |

The defaults are in `src/config.py`.

**Demo** (`src/main.py`): its values are fixed in the code, not settings. The
demo is written for the support-ticket model `mp.decl`: its tools, arguments
and expected outcomes all come from it. So it always uses that model, even
when `GOVERNANCEKIT_MODEL_PATH` names another one. To govern a different
process, set `GOVERNANCEKIT_MODEL_PATH` in your own application, and write a
demo for that model.

## Run the demo

The demo requires Python 3.11 or newer and, optionally, Docker. It uses two
terminals: one for the GovernanceKit service and one for the demo. Run the
commands from the project root.

Set up the project:

```bash
git submodule update --init --recursive # To download the submodule
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
cp .env.example .env
```

Set a password in `GK_ADMIN_SECRET` in `.env`. Both the plugin and the
GovernanceKit server read it from there, so it is set in one place.

In a second terminal, start the GovernanceKit service from the project root:

```bash
docker compose up --build
```

Without Docker, start it with uvicorn instead, giving it the same `.env`:

```bash
.venv/bin/python -m pip install -e "dependencies/governancekit[server]"
.venv/bin/python -m uvicorn governancekit.server.main:app --port 8000 --env-file .env
```

Once the service is running, return to the first terminal and start the demo:

```bash
.venv/bin/python src/main.py
```

With Docker, you can also follow the demo live in GovernanceKit's frontend:
open http://localhost:3000, log in as `admin` with the password from
`GK_ADMIN_SECRET`, and open the Monitors tab. (Without Docker there is no
frontend)

The demo prints what was allowed, blocked and waited for, and whether each trace
followed the rules. 

## Tests

The tests start their own GovernanceKit server and run the plugin against it,
so you don't need Docker, a running server or a `.env` file.

```bash
.venv/bin/python -m pip install -r requirements-dev.txt
.venv/bin/python -m pytest
```

`tests/test_plugin.py` checks what the plugin allows, blocks and waits for, and
how cases, agents and traces fit together. `tests/test_config.py` checks the
settings. `tests/scenario.py` has small helpers for writing new scenarios.
