# Architecture

The project has two runtime parts. The first is a NeMo Relay application with
the policy_checker_plugin. The second is GovernanceKit, which checks actions
against an MP-Declare model and shows the traces in its frontend.

```mermaid
flowchart LR
  subgraph host["NeMo Relay application"]
    relay["NeMo Relay runtime"]
    plugin["Policy plugin<br/>src/plugin.py"]
    tools["Tools"]
    config["Settings<br/>src/config.py + .env"]
    model["MP-Declare model<br/>.decl file"]
    config -.-> plugin
    model -.-> plugin
    relay -->|"1"| plugin
    plugin -->|"3"| tools
    tools -->|"4"| plugin
    plugin -->|"6"| relay
  end

  subgraph gk["GovernanceKit submodule"]
    direction TB
    ui["Frontend<br/>localhost:3000"]
    api["FastAPI service"]
    engine["MonitorRegistry<br/>MP-Declare engine"]
    state["Agents, traces, monitors<br/>and audit state"]
    ui <-->|"requests and live updates"| api
    api --> engine
    api --> state
  end

  plugin -.->|"login and model registration"| api
  plugin -->|"2, 5"| api
```

Dashed arrows happen once, when the plugin starts. The plugin reads its
settings and the model, logs in to GovernanceKit and registers the model.

Numbered arrows happen on every tool call, in this order.

1. NeMo Relay passes the tool call to the plugin. It also sends scope events,
   so the plugin knows which agent and case the call belongs to.
2. The plugin asks GovernanceKit to begin the activity and gets back allowed,
   denied or wait.
3. If allowed, the plugin invokes the tool.
4. The tool returns its result or error.
5. The plugin reports the outcome to GovernanceKit.
6. The plugin returns the tool result, the tool error or the denial to
   NeMo Relay.

## Project layout

```text
src/
  plugin.py      GovernanceKit policy plugin
  config.py      environment and project-path settings
  main.py        demo entry point
dependencies/
  governancekit/ GovernanceKit service (Git submodule)
plugin.toml      enables the plugin in NeMo Relay
compose.yaml     runs GovernanceKit with this project's .env
tests/           project tests
```

## Tool-call lifecycle

1. NeMo Relay loads the enabled plugin from [plugin.toml](./plugin.toml).
   The plugin reads its service URL, credentials and model path through
   [src/config.py](./src/config.py). It then logs in to GovernanceKit and
   registers the MP-Declare model with the API.
2. Before a tool runs, the plugin finds the current agent and trace and asks
   GovernanceKit to begin the activity with its arguments. The API checks the
   activity against the model and returns allowed, denied or wait.
   On wait the plugin retries until the activity is allowed or a timeout
   is reached. A denied activity never reaches the tool.
3. If the activity is allowed, NeMo Relay runs the tool. The plugin then
   reports whether it completed, failed or was aborted. Only completed
   activities count towards the model's rules.
4. When a case scope ends, the plugin ends its trace. GovernanceKit checks the
   finished trace against the model and keeps its audit history. The frontend
   updates live as this happens.

## Agents, cases and traces

The plugin maps NeMo Relay scopes to GovernanceKit concepts.

- Each agent scope is a GovernanceKit agent.
- A case is the outermost scope that agent scopes are nested in, for example
  a ticket-42 scope. Each case has one trace, so all agents working on the
  same case share it.
- Scopes in between are ignored, and the agent is the scope the tool call
  runs in.
- An agent scope that is not nested in any other scope is its own case and
  gets a trace of its own.
- The first agent to act in a case starts the trace. Other agents join it
  automatically when they act. If the case is restricted, only agents that an
  admin has added may join.

## Thread safety

Several agents can call tools at the same time, so the plugin is called
concurrently. NeMo Relay itself is safe to use from many tasks, but it does
not protect the plugin's own state. The application, the plugin and
GovernanceKit each handle part of the problem.

The application must give each agent its own scope stack. It does this by
starting every agent as its own asyncio task with
nemo_relay.fork_asyncio_context(). If the tasks share one stack, the plugin
cannot tell them apart, and a tool call can be credited to the wrong agent.

Inside the plugin, two locks prevent duplicates. When two agents in the same
case act at the same moment, both could see that no trace exists and each
start one. The plugin checks for the trace and creates it under one lock, so
the second agent joins the trace the first one started. A separate lock per
agent name makes sure each agent is registered with GovernanceKit only once,
without making other agents wait.

NeMo Relay delivers scope events from a separate thread, and they can arrive
just after the tool call that needs them. The plugin therefore waits up to
two seconds for the agent's scope before deciding which case the call
belongs to.

The plugin never blocks the event loop. Its calls to GovernanceKit run in
worker threads, so an agent that is told to wait can keep retrying while
the other agents continue, and the activity it is waiting for can still
finish.

Finally, the plugin assumes that GovernanceKit handles concurrent requests
on the same trace correctly. That part is GovernanceKit's responsibility and
is not covered by this project.
