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
