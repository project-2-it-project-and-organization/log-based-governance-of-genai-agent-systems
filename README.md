# Log-Based governance of genai agent systems

This is a project for the course "it-projekt och organisation" at Umeå university HT26.

## Purpose

This project demonstrates how to govern AI-agent actions using rules evaluated
against a trace of prior actions. Before a tool runs, a policy plugin asks
GovernanceKit whether the requested action is allowed in the current process.
For example, the policy requires identity verification before an agent can
view an account.

The demo uses simple placeholder tools and has two parts:

- **A:** one agent on its own trace. It shows denied calls, an unknown tool, a
  call that waits for another to finish, and a tool that crashes.
- **B:** three agents sharing one trace, working on a refund together.

Agent scopes nested inside the same outer scope share a trace. An agent scope
that is not nested in anything gets a trace of its own.

## Project layout

```text
src/
  main.py       demo entry point
  plugin.py     GovernanceKit policy plugin
  config.py     environment and project-path settings
dependencies/
  governancekit/ GovernanceKit service (Git submodule)
tests/          project tests
```

## Run the demo

The demo requires Python 3.11 or newer and, optionally, Docker. Run these commands from the
project root in PowerShell:

```powershell
git submodule update --init --recursive
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
Copy-Item .env.example .env
```

Set the values in the root `.env`. In particular,
`GOVERNANCEKIT_ADMIN_PASSWORD` must match `GK_ADMIN_SECRET` in
`dependencies/governancekit/.env`.

In a second PowerShell window, start the GovernanceKit service:

```powershell
Set-Location dependencies\governancekit
Copy-Item .env.example .env
```

Set `GK_ADMIN_SECRET` in that `.env` to the same value as
`GOVERNANCEKIT_ADMIN_PASSWORD` in the root `.env`, then run:

```powershell
docker compose up --build
```

Without Docker, start the service from the project root instead. This needs no
`.env` file in `dependencies/governancekit`; use the same password as in the
root `.env`:

```powershell
.\.venv\Scripts\python.exe -m pip install -e "dependencies/governancekit[server]"
$env:GK_ADMIN_SECRET = "<password>"
.\.venv\Scripts\python.exe -m uvicorn governancekit.server.main:app --port 8000
```

Once the service is running, return to the project root in the first window and
start the demo using the virtual environment's Python:

```powershell
.\.venv\Scripts\python.exe src\main.py
```

The demo prints what was allowed, blocked and waited for, and whether each trace
followed the rules. Local `.env` files are ignored by Git; the `.env.example` files
document the required settings.

## Tests

The tests start their own GovernanceKit server and run the plugin against it,
so you don't need Docker, a running server or a `.env` file:

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
.\.venv\Scripts\python.exe -m pytest
```

`tests/test_plugin.py` checks what the plugin allows, blocks and waits for, and
how cases, agents and traces fit together. `tests/test_config.py` checks the
settings. `tests/scenario.py` has small helpers for writing new scenarios.
