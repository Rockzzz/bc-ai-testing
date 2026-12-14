"""Register all MCP tools against a FastMCP instance."""

from __future__ import annotations

from typing import Any

from bc_ai_testing.core.orchestrator import TestOrchestrator


def register_tools(mcp: Any, orchestrator: TestOrchestrator) -> None:
    """Attach framework tools to the given FastMCP server."""

    @mcp.tool()
    def list_test_scenarios(
        area: str | None = None,
        tag: str | None = None,
        query: str | None = None,
    ) -> dict[str, Any]:
        """Discover available Business Central test scenarios.

        Filter by functional area (sales, purchase, finance, inventory, warehouse,
        manufacturing, hr, custom, ...), tag, or free-text query.
        """
        scenarios = orchestrator.list_scenarios(area=area, tag=tag, query=query)
        return {
            "count": len(scenarios),
            "scenarios": [s.model_dump(mode="json") for s in scenarios],
        }

    @mcp.tool()
    def get_test_scenario(scenario_id: str) -> dict[str, Any]:
        """Return the full definition of a single test scenario including steps."""
        scenario = orchestrator.get_scenario(scenario_id)
        return scenario.model_dump(mode="json")

    @mcp.tool()
    def discover_tests_from_request(request: str, limit: int = 10) -> dict[str, Any]:
        """Match natural-language testing requirements to known scenarios.

        Example: "Verify that releasing a sales order posts the correct G/L entries."
        """
        matches = orchestrator.discover_from_request(request, limit=limit)
        return {
            "request": request,
            "matches": [m.model_dump(mode="json") for m in matches],
        }

    @mcp.tool()
    def create_test_plan(
        request: str,
        scenario_ids: list[str] | None = None,
        title: str | None = None,
    ) -> dict[str, Any]:
        """Generate a structured, human-approvable test plan from a natural-language request.

        Optionally pin exact scenario_ids; otherwise scenarios are auto-discovered.
        Data-changing steps will require approval before execution.
        """
        plan = orchestrator.create_plan_from_request(
            request,
            scenario_ids=scenario_ids,
            title=title,
        )
        return plan.model_dump(mode="json")

    @mcp.tool()
    def submit_test_plan_for_approval(plan_id: str) -> dict[str, Any]:
        """Create approval requests for every data-changing step in a plan.

        Returns pending approval payloads that a human must accept or reject.
        """
        return orchestrator.submit_plan_for_approval(plan_id)

    @mcp.tool()
    def list_pending_approvals(plan_id: str | None = None) -> dict[str, Any]:
        """List approval requests still waiting for a human decision."""
        pending = orchestrator.list_pending_approvals(plan_id)
        return {
            "count": len(pending),
            "approvals": [p.model_dump(mode="json") for p in pending],
        }

    @mcp.tool()
    def decide_approval(
        request_id: str,
        approved: bool,
        decided_by: str = "human",
        reason: str | None = None,
    ) -> dict[str, Any]:
        """Disabled for MCP agents — human approval must use the CLI or desktop UI.

        Mutating Business Central operations MUST be approved by a trusted human
        channel before execute_test_plan. AI-supplied decided_by values are rejected.
        """
        raise PermissionError(
            "MCP agents cannot approve operations or access the approval gate secret. "
            "Use an interactive TTY session: "
            "bc-ai-testing approvals decide <request_id> --approve"
        )

    @mcp.tool()
    def get_test_plan(plan_id: str) -> dict[str, Any]:
        """Fetch the current state of a test plan."""
        return orchestrator.get_plan(plan_id).model_dump(mode="json")

    @mcp.tool()
    async def execute_test_plan(plan_id: str) -> dict[str, Any]:
        """Execute an approved test plan against Business Central adapters.

        Fails if any mutating step still lacks human approval.
        """
        run = await orchestrator.execute_plan(plan_id)
        return run.model_dump(mode="json")

    @mcp.tool()
    def get_test_run(run_id: str) -> dict[str, Any]:
        """Retrieve a completed or in-progress test run including verification summary."""
        return orchestrator.get_run(run_id).model_dump(mode="json")

    @mcp.tool()
    def list_test_runs(limit: int = 20) -> dict[str, Any]:
        """List recent test runs from SQLite history."""
        runs = orchestrator.list_runs(limit=limit)
        return {
            "count": len(runs),
            "runs": [r.model_dump(mode="json") for r in runs],
        }

    @mcp.tool()
    def reload_scenarios() -> dict[str, Any]:
        """Reload scenario YAML/JSON definitions from disk."""
        count = orchestrator.reload_scenarios()
        return {"loaded": count}
