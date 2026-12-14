from bc_ai_testing.config.settings import Settings
from bc_ai_testing.core.policy_engine import PolicyEngine
from bc_ai_testing.core.verification_engine import VerificationEngine
from bc_ai_testing.models.plan import TestPlanStep
from bc_ai_testing.models.scenario import (
    AdapterType,
    AssertionOperator,
    AssertionSpec,
    OperationKind,
)


def test_policy_require_mode() -> None:
    policy = PolicyEngine(Settings(approval_mode="require"))
    assert policy.requires_approval(OperationKind.CREATE) is True
    assert policy.requires_approval(OperationKind.QUERY) is True


def test_policy_auto_readonly() -> None:
    policy = PolicyEngine(Settings(approval_mode="auto_readonly"))
    assert policy.requires_approval(OperationKind.QUERY) is False
    assert policy.requires_approval(OperationKind.DELETE) is True
    assert policy.risk_level(OperationKind.DELETE) == "critical"
    assert policy.risk_level(OperationKind.RELEASE) == "high"
    assert policy.risk_level(OperationKind.CREATE) == "medium"


def test_yaml_cannot_bypass_mutating_approval() -> None:
    policy = PolicyEngine(Settings(approval_mode="auto_all"))
    # Explicit false from scenario YAML must be ignored for mutations
    assert policy.requires_approval(OperationKind.CREATE, explicit=False) is True
    assert policy.requires_approval(OperationKind.CUSTOM, explicit=False) is True
    assert policy.may_auto_approve(OperationKind.CREATE) is False


def test_verification_equals() -> None:
    engine = VerificationEngine()
    step = TestPlanStep(
        id="s1",
        name="check",
        adapter=AdapterType.BC_API,
        operation=OperationKind.VERIFY,
        assertions=[
            AssertionSpec(
                name="status",
                path="status",
                operator=AssertionOperator.EQUALS,
                expected="Released",
            )
        ],
    )
    results = engine.evaluate_step(step, {"status": "Released"})
    assert results[0].outcome.value == "passed"
    results_fail = engine.evaluate_step(step, {"status": "Open"})
    assert results_fail[0].outcome.value == "failed"
