import pytest

from bc_ai_testing.core.orchestrator import TestOrchestrator
from bc_ai_testing.models.approval import ApprovalDecision
from bc_ai_testing.models.plan import PlanStatus


def test_create_plan_and_approvals(orchestrator: TestOrchestrator) -> None:
    plan = orchestrator.create_plan_from_request(
        "Test releasing a sales order",
        scenario_ids=["sales.order.release"],
    )
    assert plan.status == PlanStatus.DRAFT
    assert len(plan.steps) >= 2

    submission = orchestrator.submit_plan_for_approval(plan.id)
    assert submission["status"] in {"awaiting_approval", "approved"}
    pending = orchestrator.list_pending_approvals(plan.id)
    assert pending  # create + release require approval in require mode

    for request in pending:
        orchestrator.decide_approval(
            ApprovalDecision(request_id=request.id, approved=True, decided_by="pytest")
        )

    refreshed = orchestrator.get_plan(plan.id)
    assert refreshed.status == PlanStatus.APPROVED
    assert not refreshed.pending_approvals


@pytest.mark.asyncio
async def test_execute_blocks_without_approval(orchestrator: TestOrchestrator) -> None:
    plan = orchestrator.create_plan_from_request(
        "Receive a purchase order",
        scenario_ids=["purchase.order.receive"],
    )
    orchestrator.submit_plan_for_approval(plan.id)
    with pytest.raises(PermissionError):
        await orchestrator.execute_plan(plan.id)


def test_readonly_finance_scenario_listed(orchestrator: TestOrchestrator) -> None:
    scenarios = orchestrator.list_scenarios(area="finance")
    assert any(s.id == "finance.gl.entries.query" for s in scenarios)
    assert scenarios[0].mutating is False
