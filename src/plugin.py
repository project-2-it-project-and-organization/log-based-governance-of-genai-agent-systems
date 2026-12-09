import asyncio
import logging
import threading
from dataclasses import dataclass, field
from typing import Any

import nemo_relay
import requests

from config import project_path_setting, required_setting

log = logging.getLogger("policy_checker_plugin")

# How long a tool call may wait for a WAIT decision to turn into ALLOWED
WAIT_TIMEOUT_SECONDS = 30.0
# Pause between retries of a WAIT decision: starts small, doubles up to the max
WAIT_FIRST_DELAY_SECONDS = 0.25
WAIT_MAX_DELAY_SECONDS = 5.0

# How long a tool call waits for its agent scope's start event (see _case_of)
SCOPE_EVENT_WAIT_SECONDS = 2.0


class PolicyViolation(RuntimeError):
    """Raised to block a tool call that the governance engine did not allow."""


@dataclass
class Agent:
    agent_id: str
    token: str


@dataclass
class Trace:
    case_name: str  # name of the scope the trace belongs to, e.g. "ticket-42"
    trace_id: str
    owner_token: str  # token of the agent that started the trace
    agent_names: set[str] = field(default_factory=set)  # agents allowed on it


# The governance plugin: wraps every tool call, asks the engine for permission
# before the tool runs, and records the real outcome after it has run.
#
# How NeMo Relay scopes map to governancekit:
# - every Agent scope name is one governancekit agent
# - every case is one trace. The case is the outermost scope an agent scope is
#   nested in, e.g. a "ticket-42" scope with agent scopes "anna" and "erik"
#   inside it: both agents then work on the same trace. An agent scope that is
#   not nested in anything is its own case, with a trace of its own.
# - the agent that acts first in a case starts its trace. By default, the
#   plugin adds every other agent that acts in the case to the trace. A case
#   can instead be restricted (restrict_case): then only agents an admin has
#   added (add_agent) may join, and the server refuses the others.
class policy_checker_plugin:
    # https://docs.nvidia.com/nemo/relay/build-plugins/fundamentals/plugin-shape

    # Reads the settings from the environment (.env), see config.py
    def __init__(self) -> None:
        self.base_url = required_setting("GOVERNANCEKIT_BASE_URL").rstrip("/")
        self.admin_username = required_setting("GOVERNANCEKIT_ADMIN_USERNAME")
        self.admin_password = required_setting("GOVERNANCEKIT_ADMIN_PASSWORD")
        self.model_path = project_path_setting("GOVERNANCEKIT_MODEL_PATH")
        if not self.model_path.is_file():
            raise FileNotFoundError(f"GovernanceKit model not found: {self.model_path}")

        try:
            self.request_timeout = float(
                required_setting("GOVERNANCEKIT_REQUEST_TIMEOUT_SECONDS")
            )
        except ValueError as error:
            raise ValueError(
                "GOVERNANCEKIT_REQUEST_TIMEOUT_SECONDS must be a positive number"
            ) from error
        if self.request_timeout <= 0:
            raise ValueError(
                "GOVERNANCEKIT_REQUEST_TIMEOUT_SECONDS must be a positive number"
            )

    # Needs to return diagnostics. Verify input. Should not do anything lasting
    def validate(self, config: dict[str, Any]) -> list[dict[str, str]]:
        return []

    # Receives the plugin context. Uploads the ruleset and installs the tool
    # execution intercept and the subscriber that follows scopes.
    def register(
        self, config: dict[str, Any], context: nemo_relay.plugin.PluginContext
    ) -> None:

        self.admin_token = self._login(self.admin_username, self.admin_password)

        # Registers the model, i.e. the ruleset our guardrail checks against.
        # validate_payloads makes the server reject activities that are not
        # declared in the model (and payloads that don't fit it) with a 422,
        # instead of silently allowing them.
        with self.model_path.open(encoding="utf-8") as f:
            decl = f.read()
        response = requests.post(
            f"{self.base_url}/models",
            headers=self._auth(self.admin_token),
            json={"decl": decl, "validate_payloads": True},
            timeout=self.request_timeout,
        )
        response.raise_for_status()
        self.model_id = response.json()["model_id"]

        # Every open scope: uuid -> (name, parent uuid). Filled from scope start
        # events, so we can find the case scope an agent scope is nested in.
        self._scopes_changed = threading.Condition()
        self._scopes: dict[str, tuple[str, str | None]] = {}

        self._lock = threading.Lock()
        self._agents: dict[str, Agent] = {}  # agent scope name -> agent
        self._agent_locks: dict[str, threading.Lock] = {}  # one per agent name
        self._traces: dict[str, Trace] = {}  # case scope uuid -> trace
        # Cases (by name) that only agents added by an admin may join, and the
        # agents the admin added to each case
        self._restricted: set[str] = set()
        self._admitted: dict[str, set[str]] = {}

        # The execution intercept wraps the tool itself, so we can begin the
        # activity before the tool runs and finish it with the real outcome.
        # https://docs.nvidia.com/nemo/relay/latest/reference/api/rust-library-reference/nemo-relay/api/registry/enum-runtimeregistrationkind
        context.register_tool_execution_intercept(
            name="policy_checker_plugin", priority=0, callback=self.govern_tool_call
        )
        # Follows scopes starting and ending, and ends a trace with its case
        context.register_subscriber(
            name="policy_checker_plugin_scopes", callback=self._on_event
        )

    # Called by NeMo Relay around every tool call.
    async def govern_tool_call(self, ctx, next_call):
        scope = nemo_relay.scope.get_handle()
        trace_id, agent_token = await asyncio.to_thread(self._trace_for, scope)

        # Blocks (raises PolicyViolation) unless the engine allows the call
        instance_id = await self._begin_activity(
            trace_id, agent_token, ctx.tool_name, ctx.args
        )

        # Run the real tool, then tell the engine how it actually went.
        # Only completed activities count towards the rules.
        try:
            result = await next_call(ctx.args)
        except asyncio.CancelledError:
            await self._finish_activity(trace_id, agent_token, instance_id, "aborted")
            raise
        except Exception:
            await self._finish_activity(trace_id, agent_token, instance_id, "failed")
            raise
        await self._finish_activity(trace_id, agent_token, instance_id, "completed")
        return nemo_relay.ToolExecutionInterceptOutcome(
            result.result, annotation=result.annotation
        )

    # Begins the activity on the trace. Retries while the decision is WAIT.
    # Returns the activity's instance id once it is ALLOWED.
    async def _begin_activity(
        self, trace_id: str, agent_token: str, activity: str, args: nemo_relay.Json
    ) -> str:
        loop = asyncio.get_running_loop()
        deadline = loop.time() + WAIT_TIMEOUT_SECONDS
        delay = WAIT_FIRST_DELAY_SECONDS

        while True:
            response = await asyncio.to_thread(
                requests.post,
                f"{self.base_url}/traces/{trace_id}/activities",
                headers=self._auth(agent_token),
                json={"activity": activity, "payload": args},
                timeout=self.request_timeout,
            )
            # 422: the activity isn't declared in the model, or its payload
            # doesn't fit it (e.g. a method outside the allowed values)
            if response.status_code == 422:
                raise PolicyViolation(
                    f"{activity} denied: not allowed by the model "
                    f"({response.json().get('detail')})"
                )
            # 404: the server doesn't let this agent see the trace, because
            # an admin hasn't added it (only happens in a restricted case)
            if response.status_code == 404:
                raise PolicyViolation(
                    f"{activity} denied: this agent may not work on the trace, "
                    f"an admin has not added it ({response.json().get('detail')})"
                )
            response.raise_for_status()
            data = response.json()
            decision = data["decision"]

            if decision == "allowed":
                return data["instance_id"]
            if decision == "denied":
                raise PolicyViolation(
                    f"{activity} denied: violates {data.get('blocking')}"
                )
            if decision != "wait":
                raise PolicyViolation(
                    f"{activity} blocked: unexpected decision {decision!r}"
                )

            # WAIT: it may become allowed once a running activity finishes
            # or a time window opens. Try again after a short pause.
            remaining = deadline - loop.time()
            if remaining <= 0:
                raise PolicyViolation(
                    f"{activity} blocked: still waiting after "
                    f"{WAIT_TIMEOUT_SECONDS:g}s on {data.get('blocking')}"
                )
            log.info("%s must wait on %s, retrying", activity, data.get("blocking"))
            await asyncio.sleep(min(delay, remaining))
            delay = min(delay * 2, WAIT_MAX_DELAY_SECONDS)

    async def _finish_activity(
        self, trace_id: str, agent_token: str, instance_id: str, status: str
    ) -> None:
        response = await asyncio.to_thread(
            requests.post,
            f"{self.base_url}/traces/{trace_id}/activities/{instance_id}/finish",
            headers=self._auth(agent_token),
            json={"status": status},
            timeout=self.request_timeout,
        )
        response.raise_for_status()

    # The outermost scope this agent scope is nested in, as (uuid, name):
    # the case whose trace the agent works on. The agent scope itself when it
    # is not nested in anything (the runtime's root scope doesn't count).
    #
    # Scope start events reach the subscriber shortly after the scope starts,
    # so this agent's tool call can come first. Events arrive in order: once
    # the agent scope's own start has arrived, so have those of the scopes
    # around it. Wait for it, briefly.
    def _case_of(self, scope) -> tuple[str, str]:
        case_uuid, case_name = scope.uuid, scope.name
        with self._scopes_changed:
            seen = self._scopes_changed.wait_for(
                lambda: scope.uuid in self._scopes, timeout=SCOPE_EVENT_WAIT_SECONDS
            )
            if not seen:
                log.warning(
                    "start of scope %r not seen yet, giving it a trace of its own",
                    scope.name,
                )
            parent = scope.parent_uuid
            while parent in self._scopes:
                case_uuid = parent
                case_name, parent = self._scopes[parent]
        return case_uuid, case_name

    # Makes `case_name` a restricted case: besides the agent that starts its
    # trace, only agents added with add_agent may work on it. Call it before
    # the case's first tool call.
    def restrict_case(self, case_name: str) -> None:
        with self._lock:
            self._restricted.add(case_name)

    # As admin: let `agent_name` work on the case `case_name`. Adds it to the
    # case's trace right away if the trace has started, else once it starts.
    async def add_agent(self, case_name: str, agent_name: str) -> None:
        await asyncio.to_thread(self._admit, case_name, agent_name)

    def _admit(self, case_name: str, agent_name: str) -> None:
        agent = self._agent(agent_name)
        with self._lock:
            self._admitted.setdefault(case_name, set()).add(agent_name)
            for trace in self._traces.values():
                if trace.case_name == case_name and agent_name not in trace.agent_names:
                    self._add_to_trace(trace, agent_name, agent)
        log.info("admin let agent %r work on %r", agent_name, case_name)

    # Whether `agent_name` may join the trace of case `case_name`
    def _may_join(self, case_name: str, agent_name: str) -> bool:
        return case_name not in self._restricted or agent_name in self._admitted.get(
            case_name, set()
        )

    # As admin: adds an agent to a running trace. Only agents on a trace may
    # act on it, and only an admin may add one. Call with self._lock held.
    def _add_to_trace(self, trace: Trace, agent_name: str, agent: Agent) -> None:
        response = requests.post(
            f"{self.base_url}/traces/{trace.trace_id}/agents",
            headers=self._auth(self.admin_token),
            json={"agent_id": agent.agent_id},
            timeout=self.request_timeout,
        )
        response.raise_for_status()
        trace.agent_names.add(agent_name)
        log.info(
            "agent %r joined trace %s for %r",
            agent_name,
            trace.trace_id,
            trace.case_name,
        )

    # The trace for the case this agent scope belongs to, and the agent's token.
    # Starts the trace on the case's first tool call, and adds later agents to
    # the running trace if they may join it.
    def _trace_for(self, scope) -> tuple[str, str]:
        case_uuid, case_name = self._case_of(scope)
        agent = self._agent(scope.name)
        with self._lock:
            trace = self._traces.get(case_uuid)
            if trace is None:
                # The first agent to act in this case starts its trace
                response = requests.post(
                    f"{self.base_url}/traces",
                    headers=self._auth(agent.token),
                    json={"model_id": self.model_id},
                    timeout=self.request_timeout,
                )
                response.raise_for_status()
                trace = Trace(
                    case_name=case_name,
                    trace_id=response.json()["trace_id"],
                    owner_token=agent.token,
                    agent_names={scope.name},
                )
                self._traces[case_uuid] = trace
                log.info(
                    "agent %r started trace %s for %r",
                    scope.name,
                    trace.trace_id,
                    case_name,
                )
            elif scope.name not in trace.agent_names:
                if self._may_join(case_name, scope.name):
                    self._add_to_trace(trace, scope.name, agent)
                else:
                    # Restricted case and no admin added this agent: leave it
                    # off the trace, so the server refuses its activities
                    log.info(
                        "agent %r is not on the trace for %r: no admin added it",
                        scope.name,
                        case_name,
                    )
            return trace.trace_id, agent.token

    # The agent for this scope name, registering it the first time. Registering
    # happens under a lock of its own per name, so two calls by a new agent
    # don't register it twice, and other agents' calls don't wait for it.
    def _agent(self, name: str) -> Agent:
        with self._lock:
            name_lock = self._agent_locks.setdefault(name, threading.Lock())
        with name_lock:
            with self._lock:
                agent = self._agents.get(name)
            if agent is None:
                agent = self._register_agent(name)
                with self._lock:
                    self._agents[name] = agent
            return agent

    # Registers an agent with the engine and logs in as it
    def _register_agent(self, name: str) -> Agent:
        registration = requests.post(
            f"{self.base_url}/agents",
            headers=self._auth(self.admin_token),
            json={"agent_name": name},
            timeout=self.request_timeout,
        )
        registration.raise_for_status()
        agent_id = registration.json()["agent_info"]["agent_id"]
        agent_secret = registration.json()["secret"]
        return Agent(agent_id=agent_id, token=self._login(agent_id, agent_secret))

    # Keeps the scope map up to date, and ends a case's trace when the case
    # scope closes, logging whether the case followed the rules.
    def _on_event(self, event) -> None:
        if event.kind != "scope":
            return
        if event.scope_category == "start":
            with self._scopes_changed:
                self._scopes[event.uuid] = (event.name, event.parent_uuid)
                self._scopes_changed.notify_all()
            return

        with self._scopes_changed:
            self._scopes.pop(event.uuid, None)
        with self._lock:
            trace = self._traces.pop(event.uuid, None)
        if trace is not None:
            self._end_trace(trace)

    def _end_trace(self, trace: Trace) -> None:
        try:
            response = requests.post(
                f"{self.base_url}/traces/{trace.trace_id}/end",
                headers=self._auth(trace.owner_token),
                timeout=self.request_timeout,
            )
            response.raise_for_status()
        except requests.RequestException as e:
            log.warning(
                "could not end trace %s for %r: %s", trace.trace_id, trace.case_name, e
            )
            return
        data = response.json()
        agents = ", ".join(sorted(trace.agent_names))
        if data["conformant"]:
            log.info("trace for %r (%s) ended: conformant", trace.case_name, agents)
        else:
            log.warning(
                "trace for %r (%s) ended with violations: %s",
                trace.case_name,
                agents,
                data["violations"],
            )

    def _login(self, username: str, password: str) -> str:
        response = requests.post(
            f"{self.base_url}/token",
            data={"username": username, "password": password},
            timeout=self.request_timeout,
        )
        response.raise_for_status()
        return response.json()["access_token"]

    @staticmethod
    def _auth(token: str) -> dict[str, str]:
        return {"Authorization": f"Bearer {token}"}
