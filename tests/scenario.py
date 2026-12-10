"""Small helpers to write test scenarios: cases, agents and tool calls."""

import asyncio

import nemo_relay


def case(name: str):
    """A case scope, e.g. a ticket: every agent inside it shares one trace."""
    return nemo_relay.scope.scope(name, nemo_relay.ScopeType.Custom)


def agent(name: str):
    """An agent scope. Its name is the agent's name in GovernanceKit."""
    return nemo_relay.scope.scope(name, nemo_relay.ScopeType.Agent)


def as_agent(name: str, work) -> asyncio.Task:
    """Runs `work(handle)` as agent `name` in its own task, so several agents
    can act at the same time (like as_agent in src/main.py)."""

    async def run() -> None:
        with agent(name) as handle:
            await work(handle)

    return asyncio.create_task(run(), context=nemo_relay.fork_asyncio_context())


async def call(
    handle,
    tool: str,
    args: dict | None = None,
    *,
    seconds: float = 0.0,
    fail: bool = False,
    ran: list | None = None,
) -> None:
    """
    Calls a dummy tool through NeMo Relay, so the plugin checks it.
    The tool takes `seconds`, raises ConnectionError if `fail`, and appends
    its name to `ran` when it actually runs.
    """

    async def tool_fn(tool_args) -> nemo_relay.ToolExecutionResult:
        if ran is not None:
            ran.append(tool)
        await asyncio.sleep(seconds)
        if fail:
            raise ConnectionError(f"{tool} broke")
        return nemo_relay.ToolExecutionResult({"status": "ok"})

    await nemo_relay.tools.execute(tool, args or {}, tool_fn, handle=handle)
