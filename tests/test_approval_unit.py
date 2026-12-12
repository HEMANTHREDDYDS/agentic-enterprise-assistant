"""Phase 7 approval unit tests: digest, submission checks and
export checks. No database or LLM."""

import copy

import pytest

from workflows.approval import (
    approval_stop_node,
    compute_digest,
    export_check,
    route_approval,
    verify_submission
)


REQUEST = "11111111-1111-1111-1111-111111111111"


@pytest.fixture
def state(tmp_path):

    chart = tmp_path / "churn.png"

    chart.write_bytes(b"chart-v1")

    return {
        "thread_id": "t-1",
        "question": "Analyse churn",
        "report": {"executive_summary": "Churn is 26.54% [A1]."},
        "validation": {"approved": True},
        "evidence": {"A1": {"overall_churn_rate": 26.54}},
        "charts": [str(chart)]
    }


def approved_state(state):

    digest = compute_digest(state, REQUEST)

    return {
        **state,
        "approval": {"request_id": REQUEST, "digest": digest},
        "approval_decision": {
            "decision": "approved",
            "request_id": REQUEST,
            "digest": digest,
            "reviewer_id": "alice"
        }
    }


def test_digest_is_stable_and_order_independent(state):

    reordered = dict(reversed(list(state.items())))

    assert compute_digest(state, REQUEST) == compute_digest(reordered, REQUEST)

    assert len(compute_digest(state, REQUEST)) == 64


@pytest.mark.parametrize(
    "change",
    [
        lambda s: s["report"].update(executive_summary="Churn is 5%."),
        lambda s: s["evidence"]["A1"].update(overall_churn_rate=5.0),
        lambda s: s.update(question="Something else"),
        lambda s: s.update(thread_id="t-2"),
        lambda s: s["validation"].update(approved=False),
    ]
)
def test_digest_changes_with_export_inputs(state, change):

    before = compute_digest(state, REQUEST)

    changed = copy.deepcopy(state)

    change(changed)

    assert compute_digest(changed, REQUEST) != before


def test_digest_binds_request_id_and_chart_bytes(state):

    before = compute_digest(state, REQUEST)

    assert compute_digest(state, "22222222-2222-2222-2222-222222222222") != before

    with open(state["charts"][0], "wb") as chart:
        chart.write(b"chart-v2")

    assert compute_digest(state, REQUEST) != before


def test_verify_submission():

    approval = {"request_id": REQUEST, "digest": "d" * 64}

    good = {
        "request_id": REQUEST,
        "digest": "d" * 64,
        "decision": "approved",
        "reviewer_id": "alice"
    }

    assert verify_submission(approval, good) == []

    assert verify_submission(approval, "approved") == [
        "Decision must be an object"
    ]

    for field, value in [
        ("request_id", "other"),
        ("digest", "e" * 64),
        ("decision", "maybe"),
        ("reviewer_id", "")
    ]:
        assert verify_submission(approval, {**good, field: value})


def test_export_check_passes_only_for_matching_approval(state):

    assert export_check(approved_state(state)) == []


@pytest.mark.parametrize(
    "mutate, problem",
    [
        (lambda s: s["approval_decision"].update(decision="rejected"),
         "not been approved"),
        (lambda s: s["approval_decision"].update(reviewer_id=""),
         "no reviewer"),
        (lambda s: s["approval_decision"].update(digest="x" * 64),
         "does not match"),
        (lambda s: s["report"].update(executive_summary="Edited"),
         "changed after review"),
        (lambda s: s["validation"].update(approved=False),
         "not passed validation"),
    ]
)
def test_export_check_blocks(state, mutate, problem):

    blocked = copy.deepcopy(approved_state(state))

    mutate(blocked)

    assert any(problem in item for item in export_check(blocked))


def test_routing_and_stop_node():

    assert route_approval({"status": "approved"}) == "finalise"

    assert route_approval({"status": "rejected"}) == "approval_stop"

    assert route_approval({"status": "approval_invalid"}) == "approval_stop"

    stopped = approval_stop_node(
        {"approval_decision": {"decision": "rejected"}}
    )

    assert stopped["status"] == "rejected"

    assert stopped["files"] == {}
