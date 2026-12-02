# Log-Based governance of genai agent systems

This is a project for the course "it-projekt och organisation" at Umeå university HT26.

## Purpose

This project demonstrates how to govern AI-agent actions using rules evaluated
against a trace of prior actions. Before a tool runs, a policy plugin asks
GovernanceKit whether the requested action is allowed in the current process.
For example, the policy requires identity verification before an agent can
view an account.

The demo uses simple placeholder tools to show this gate in action: the first
account-view attempt is denied, while identity verification is allowed. The
same model also defines refund-related rules, illustrating how process
constraints can help make agent actions safer and auditable.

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

The demo requires Python 3.11 or newer and Docker. Run these commands from the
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

Once the service is running, return to the project root in the first window and
start the demo using the virtual environment's Python:

```powershell
.\.venv\Scripts\python.exe src\main.py
```

The demo attempts one policy-blocked account view and one allowed identity
verification. Local `.env` files are ignored by Git; the `.env.example` files
document the required settings.
