"""
The plugin against a real GovernanceKit server, with the support-ticket model
in dependencies/governancekit/scenarios/mp.decl. Every test runs a small
scenario of agents making tool calls, then checks what the agents saw and
what the server recorded.
"""

import asyncio

import pytest
from scenario import agent, as_agent, call, case

from plugin import PolicyViolation

# ---------- Single calls: allowed, denied, unknown ----------


def test_allowed_call_runs_the_tool_and_is_recorded(run_scenario):
    ran = []

    async def scenario():
        with case("ticket"), agent("anna") as h:
            await call(h, "verify_identity", {"method": "bankid"}, ran=ran)

    result = run_scenario(scenario)

    assert ran == ["verify_identity"]
    assert result.begins(result.trace) == [("verify_identity", "allowed")]
    assert result.finishes(result.trace) == ["completed"]


def test_call_that_breaks_a_rule_is_blocked_before_the_tool_runs(run_scenario):
    ran = []

    async def scenario():
        # Rule: verify the customer's identity before viewing the account
        with (
            case("ticket"),
            agent("anna") as h,
            pytest.raises(PolicyViolation, match="view_account denied"),
        ):
            await call(h, "view_account", ran=ran)

    result = run_scenario(scenario)

    assert ran == []
    assert result.begins(result.trace) == [("view_account", "denied")]
    assert result.finishes(result.trace) == []


def test_tool_that_is_not_in_the_model_is_blocked(run_scenario):
    ran = []

    async def scenario():
        with (
            case("ticket"),
            agent("anna") as h,
            pytest.raises(PolicyViolation, match="not allowed by the model"),
        ):
            await call(h, "delete_customer", ran=ran)

    run_scenario(scenario)

    assert ran == []


def test_argument_value_that_is_not_in_the_model_is_blocked(run_scenario):
    ran = []

    async def scenario():
        # The model only knows the methods bankid, password and sms
        with (
            case("ticket"),
            agent("anna") as h,
            pytest.raises(PolicyViolation, match="not allowed by the model"),
        ):
            await call(h, "verify_identity", {"method": "fingerprint"}, ran=ran)

    run_scenario(scenario)

    assert ran == []


def test_rule_conditions_on_arguments_are_checked(run_scenario):
    ran = []

    async def scenario():
        with case("ticket"), agent("anna") as h:
            # A password does not count as verifying the identity
            await call(h, "verify_identity", {"method": "password"})
            with pytest.raises(PolicyViolation, match="view_account denied"):
                await call(h, "view_account", ran=ran)
            # An sms does
            await call(h, "verify_identity", {"method": "sms"})
            await call(h, "view_account", ran=ran)

    run_scenario(scenario)

    assert ran == ["view_account"]


# ---------- What happens after the tool has run ----------


def test_failed_tool_is_recorded_as_failed_and_does_not_count(run_scenario):
    async def scenario():
        with case("ticket"), agent("anna") as h:
            with pytest.raises(ConnectionError):
                await call(h, "verify_identity", {"method": "bankid"}, fail=True)
            # The verification never happened, so this is still not allowed
            with pytest.raises(PolicyViolation, match="view_account denied"):
                await call(h, "view_account")

    result = run_scenario(scenario)

    assert result.finishes(result.trace) == ["failed"]


def test_call_waits_for_a_running_activity_then_goes_ahead(run_scenario):
    ran = []

    async def scenario():
        with case("ticket"), agent("anna") as h:

            async def view_while_verifying():
                await asyncio.sleep(0.2)  # verify_identity has begun, not finished
                await call(h, "view_account", ran=ran)

            await asyncio.gather(
                call(h, "verify_identity", {"method": "bankid"}, seconds=1, ran=ran),
                view_while_verifying(),
            )

    result = run_scenario(scenario)

    # view_account only ran after verify_identity had finished
    assert ran == ["verify_identity", "view_account"]
    begins = result.begins(result.trace)
    assert ("view_account", "wait") in begins
    assert begins[-1] == ("view_account", "allowed")


# ---------- Traces: cases, agents and how they end ----------


def test_agents_in_one_case_share_one_trace(run_scenario):
    async def scenario():
        with case("ticket-42"):

            async def verifies(h):
                await call(h, "verify_identity", {"method": "bankid"})

            async def views(h):
                await call(h, "view_account")

            await as_agent("anna", verifies)
            await as_agent("erik", views)
            await as_agent("sara", views)

    result = run_scenario(scenario)

    assert result.agent_names(result.trace) == {"anna", "erik", "sara"}


def test_agents_starting_a_case_at_the_same_time_get_one_trace(run_scenario):
    async def scenario():
        with case("ticket"):

            async def verifies(h):
                await call(h, "verify_identity", {"method": "bankid"})

            await asyncio.gather(*(as_agent(n, verifies) for n in ("a1", "a2", "a3")))

    result = run_scenario(scenario)

    assert result.agent_names(result.trace) == {"a1", "a2", "a3"}


def test_rules_apply_across_agents_on_the_same_trace(run_scenario):
    async def scenario():
        with case("ticket"):

            async def verifies(h):
                await call(h, "verify_identity", {"method": "bankid"})

            async def views(h):
                await call(h, "view_account")

            # Erik may view the account because Anna verified the customer
            await as_agent("anna", verifies)
            await as_agent("erik", views)

    result = run_scenario(scenario)

    assert result.begins(result.trace) == [
        ("verify_identity", "allowed"),
        ("view_account", "allowed"),
    ]


def test_every_case_gets_its_own_trace(run_scenario):
    async def scenario():
        with case("ticket-1"), agent("anna") as h:
            await call(h, "verify_identity", {"method": "bankid"})
        # A new ticket: the verification on ticket-1 doesn't count here
        with (
            case("ticket-2"),
            agent("anna") as h,
            pytest.raises(PolicyViolation, match="view_account denied"),
        ):
            await call(h, "view_account")

    result = run_scenario(scenario)

    assert len(result.traces) == 2
    first, second = result.traces
    assert result.begins(first) == [("verify_identity", "allowed")]
    assert result.begins(second) == [("view_account", "denied")]


def test_agent_outside_any_case_gets_a_trace_of_its_own(run_scenario):
    async def scenario():
        with agent("solo") as h:
            await call(h, "verify_identity", {"method": "bankid"})

    result = run_scenario(scenario)

    assert result.agent_names(result.trace) == {"solo"}
    assert result.trace["ended_at"] is not None


def test_trace_ends_conformant_when_all_rules_are_met(run_scenario):
    async def scenario():
        with case("ticket"), agent("anna") as h:
            await call(h, "verify_identity", {"method": "bankid"})
            await call(h, "close_ticket", {"status": "resolved"})

    result = run_scenario(scenario)

    assert result.trace["ended_at"] is not None
    assert result.trace["violations"] == []


def test_trace_ends_with_violations_when_a_rule_is_left_open(run_scenario):
    async def scenario():
        # Rule: a ticket must be closed as resolved before the case ends
        with case("ticket"), agent("anna") as h:
            await call(h, "verify_identity", {"method": "bankid"})

    result = run_scenario(scenario)

    assert result.trace["ended_at"] is not None
    assert result.trace["violations"]
    assert "close_ticket" in result.trace["violations"][0]


def test_trace_stays_running_while_the_case_is_open(run_scenario, server):
    seen_while_open = []

    async def scenario():
        with case("ticket"), agent("anna") as h:
            await call(h, "verify_identity", {"method": "bankid"})
            running = await asyncio.to_thread(server.get, "/traces?ended=false")
            seen_while_open.extend(running["traces"])

    result = run_scenario(scenario)

    assert result.trace["trace_id"] in [t["trace_id"] for t in seen_while_open]
    assert result.trace["ended_at"] is not None


# ---------- A whole scenario: a large refund ----------


def test_large_refund_needs_approval_by_another_supervisor(run_scenario):
    async def scenario():
        with case("ticket"):

            async def anna_refunds_alone(h):
                with pytest.raises(PolicyViolation, match="issue_refund denied"):
                    await call(h, "issue_refund", {"amount": 20000, "resource": "anna"})

            async def erik_approves(h):
                await call(
                    h,
                    "approve_refund",
                    {
                        "amount": 20000,
                        "approver_role": "supervisor",
                        "resource": "erik",
                    },
                )

            async def sara_issues(h):
                await call(h, "issue_refund", {"amount": 20000, "resource": "sara"})

            async def sara_closes(h):
                await call(h, "close_ticket", {"status": "resolved"})

            await as_agent("anna", anna_refunds_alone)
            await as_agent("erik", erik_approves)
            await as_agent("sara", sara_issues)
            await as_agent("sara", sara_closes)

    result = run_scenario(scenario)

    assert result.begins(result.trace) == [
        ("issue_refund", "denied"),
        ("approve_refund", "allowed"),
        ("issue_refund", "allowed"),
        ("close_ticket", "allowed"),
    ]
    assert result.trace["violations"] == []


def test_approver_cannot_issue_their_own_large_refund(run_scenario):
    async def scenario():
        with case("ticket"), agent("erik") as h:
            await call(
                h,
                "approve_refund",
                {"amount": 20000, "approver_role": "supervisor", "resource": "erik"},
            )
            with pytest.raises(PolicyViolation, match="issue_refund denied"):
                await call(h, "issue_refund", {"amount": 20000, "resource": "erik"})

    run_scenario(scenario)


def test_small_refund_needs_no_approval(run_scenario):
    ran = []

    async def scenario():
        with case("ticket"), agent("anna") as h:
            await call(h, "issue_refund", {"amount": 500, "resource": "anna"}, ran=ran)

    run_scenario(scenario)

    assert ran == ["issue_refund"]


# ---------- Restricted cases: only agents an admin added may join ----------


def test_agent_not_added_by_admin_is_refused_in_a_restricted_case(run_scenario):
    ran = []

    async def scenario(governance):
        governance.restrict_case("ticket")
        with case("ticket"):

            async def anna_starts(h):
                await call(h, "verify_identity", {"method": "bankid"})

            async def sara_tries(h):
                with pytest.raises(PolicyViolation, match="may not work on the trace"):
                    await call(h, "view_account", ran=ran)

            await as_agent("anna", anna_starts)
            await as_agent("sara", sara_tries)

    result = run_scenario(scenario)

    assert ran == []
    assert result.agent_names(result.trace) == {"anna"}


def test_agent_added_by_admin_may_join_a_restricted_case(run_scenario):
    ran = []

    async def scenario(governance):
        governance.restrict_case("ticket")
        with case("ticket"):

            async def anna_starts(h):
                await call(h, "verify_identity", {"method": "bankid"})

            async def sara_views(h):
                await call(h, "view_account", ran=ran)

            await as_agent("anna", anna_starts)
            await governance.add_agent("ticket", "sara")
            await as_agent("sara", sara_views)

    result = run_scenario(scenario)

    assert ran == ["view_account"]
    assert result.agent_names(result.trace) == {"anna", "sara"}


def test_admin_can_add_an_agent_before_the_trace_has_started(run_scenario):
    async def scenario(governance):
        governance.restrict_case("ticket")
        await governance.add_agent("ticket", "sara")
        with case("ticket"):

            async def anna_starts(h):
                await call(h, "verify_identity", {"method": "bankid"})

            async def sara_views(h):
                await call(h, "view_account")

            await as_agent("anna", anna_starts)
            await as_agent("sara", sara_views)

    result = run_scenario(scenario)

    assert result.agent_names(result.trace) == {"anna", "sara"}
    assert result.begins(result.trace)[-1] == ("view_account", "allowed")


def test_restricting_one_case_does_not_restrict_others(run_scenario):
    async def scenario(governance):
        governance.restrict_case("ticket-1")
        with case("ticket-2"):

            async def anna_starts(h):
                await call(h, "verify_identity", {"method": "bankid"})

            async def sara_views(h):
                await call(h, "view_account")

            await as_agent("anna", anna_starts)
            await as_agent("sara", sara_views)

    result = run_scenario(scenario)

    assert result.agent_names(result.trace) == {"anna", "sara"}
