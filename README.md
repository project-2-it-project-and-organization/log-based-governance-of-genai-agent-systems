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
Dockerfile      builds this project's demo image
compose.yaml    runs the demo, GovernanceKit API and frontend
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

## Run with Docker

Docker Compose runs the demo and its GovernanceKit API and frontend together.
Run these commands from the project root.

If you have not cloned the repository yet, initialize its GovernanceKit
submodule too:

```bash
git clone --recurse-submodules <repository-url>
```

For an existing checkout, fetch the submodule and create the local environment
file:

```bash
git submodule update --init --recursive
cp .env.example .env
```

In PowerShell, use `Copy-Item .env.example .env` instead of `cp`. Set
`GK_ADMIN_SECRET` in `.env` to a password of your choice. The demo and server
read the same value.

```bash
docker compose up --build
```

The demo runs all six examples and prints its output in the terminal. The
GovernanceKit frontend is available at http://localhost:3000; log in as `admin`
with the password from `GK_ADMIN_SECRET` and open the Monitors tab. Stop the
services with Ctrl+C.

To run only selected demos (for example, demos 2 and 4), start the stack and
then run:

```bash
docker compose run --rm plugin 2 4
```

The command starts the API automatically if it is not already running. The
API keeps its state in memory, so traces are lost when it restarts.

## Run without Docker

The demo requires Python 3.11 or newer. From the project root, initialize the
submodule, install the project, and create `.env`:

```bash
git submodule update --init --recursive
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
cp .env.example .env
```

Set `GK_ADMIN_SECRET` in `.env`. In one terminal, start GovernanceKit:

```bash
.venv/bin/python -m pip install -e "dependencies/governancekit[server]"
.venv/bin/python -m uvicorn governancekit.server.main:app --host 127.0.0.1 --port 8000 --env-file .env
```

In another terminal, run the demo:

```bash
.venv/bin/python src/main.py
```

Pass demo numbers to run only selected examples, such as
`.venv/bin/python src/main.py 2 4`. The demo prints what was allowed, blocked
and waited for, and whether each trace followed the rules.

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
