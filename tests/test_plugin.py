import requests_mock

import plugin


def test_check_legality():
    with requests_mock.Mocker() as m:
        m.post(
            " http://localhost:8000/traces/denied_test/check",
            json={
                "decision": "denied",
                "blocking": [
                    "Precedence[verify_identity, view_account] | |T.method in (bankid, sms) |0,10,m"
                ],
            },
            status_code=201,
        )
        m.post(
            " http://localhost:8000/traces/allowed_test/check",
            json={"decision": "allowed", "blocking": []},
            status_code=201,
        )

        m.post(
            " http://localhost:8000/traces/allowed_test/activities",
            json={
                "decision": "allowed",
                "instance_id": "ec263492-13ba-43a1-91be-82ec46c89613",
                "blocking": [],
            },
            status_code=201,
        )

        m.post(
            "http://localhost:8000/traces/allowed_test/activities/ec263492-13ba-43a1-91be-82ec46c89613/finish",
            json={},
            status_code=201,
        )

        m.post(
            "http://localhost:8000/traces/wait_test/check",
            json={
                "decision": "wait",
                "blocking": [
                    "Precedence[verify_identity, view_account] | |T.method in (bankid, sms) |0,10,m"
                ],
            },
            status_code=201,
        )
        temp = plugin.policy_checker_plugin()
        temp.trace_id = "denied_test"
        temp.agent_token = "test"
        output = temp.check_legality("policy_checker_plugin", args=[])
        assert output == "denied"

        temp.trace_id = "allowed_test"
        output = temp.check_legality("policy_checker_plugin", args=[])
        assert output == None

        temp.trace_id = "wait_test"
        output = temp.check_legality("policy_checker_plugin", args=[])
        assert output == "wait"
