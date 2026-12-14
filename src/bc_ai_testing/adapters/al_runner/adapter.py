"""AL Runner adapter. The binary is operator-installed and is not vendored."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

from bc_ai_testing.adapters.al_runner.translate import (
    build_al_runner_command,
    classify_al_runner_process,
)
from bc_ai_testing.adapters.base import (
    AdapterContext,
    AdapterResult,
    BaseAdapter,
    ExecutionDisposition,
)
from bc_ai_testing.config.settings import Settings, get_settings
from bc_ai_testing.core.safety_gate import SafetyGate
from bc_ai_testing.core.write_failures import WriteFailureKind, WriteTransportError, may_auto_release
from bc_ai_testing.models.plan import TestPlanStep
from bc_ai_testing.models.scenario import AdapterType


class AlRunnerAdapter(BaseAdapter):
    """Run a local AL Runner command. This class does not download the binary."""

    adapter_type = AdapterType.AL_RUNNER

    def __init__(
        self,
        settings: Settings | None = None,
        safety_gate: SafetyGate | None = None,
        *,
        binary: str | None = None,
        timeout_seconds: float = 60,
    ) -> None:
        super().__init__(safety_gate)
        self._settings = settings or get_settings()
        self._binary = binary if binary is not None else self._settings.al_runner_bin
        self._timeout_seconds = timeout_seconds

    async def execute(self, step: TestPlanStep, context: AdapterContext) -> AdapterResult:
        binary = (self._binary or "").strip()
        project = str(step.params.get("project") or "").strip()
        if not binary or not Path(binary).is_file():
            return self._not_run(
                context,
                "al_runner_binary_missing",
                "AL Runner binary is not installed. Approval was not used.",
            )
        if not project:
            return self._not_run(
                context,
                "al_runner_project_missing",
                "AL Runner requires a project path. Approval was not used.",
            )
        try:
            command = build_al_runner_command(binary, project)
        except ValueError as exc:
            return AdapterResult(
                success=False,
                error=str(exc),
                disposition=ExecutionDisposition.NOT_RUN,
            )
        argv = [sys.executable, *command] if binary.lower().endswith(".py") else command
        intent = self._build_intent(step, context, self.resolve_params(step, context))
        try:
            async with self._write_session(intent):
                completed = self._run(argv)
                classified = classify_al_runner_process(completed.returncode, completed.stdout)
                output = {
                    "executed": True,
                    "execution": ExecutionDisposition.EXECUTED.value,
                    "ambiguous": False,
                    "exit_code": completed.returncode,
                    "engine_status": classified["engine_status"],
                    "business_verification": "absent",
                    "clean_pass": classified["clean_pass"],
                }
                context.last_output = output
                return AdapterResult(
                    success=bool(classified["success"]),
                    output=output,
                    error=None if classified["success"] else "AL Runner did not report a clean pass",
                    disposition=ExecutionDisposition.EXECUTED,
                )
        except WriteTransportError as exc:
            ambiguous = not may_auto_release(exc.kind)
            output = {
                "executed": False,
                "execution": "unknown" if ambiguous else "not_run",
                "ambiguous": ambiguous,
                "failure_kind": exc.kind.value,
                "business_verification": "absent",
            }
            context.last_output = output
            return AdapterResult(
                success=False,
                output=output,
                error=str(exc),
                disposition=(
                    ExecutionDisposition.EXECUTED if ambiguous else ExecutionDisposition.NOT_RUN
                ),
            )
        except PermissionError as exc:
            return AdapterResult(success=False, error=str(exc))

    def _run(self, argv: list[str]) -> subprocess.CompletedProcess[str]:
        try:
            return subprocess.run(
                argv,
                capture_output=True,
                text=True,
                timeout=self._timeout_seconds,
                check=False,
            )
        except subprocess.TimeoutExpired as exc:
            raise WriteTransportError(
                WriteFailureKind.REQUEST_SENT_OUTCOME_UNKNOWN,
                "AL Runner timed out",
            ) from exc
        except OSError as exc:
            raise WriteTransportError(
                WriteFailureKind.REQUEST_SENT_OUTCOME_UNKNOWN,
                "AL Runner process failed",
            ) from exc

    def _not_run(self, context: AdapterContext, reason: str, error: str) -> AdapterResult:
        output = {
            "executed": False,
            "execution": ExecutionDisposition.NOT_RUN.value,
            "ambiguous": False,
            "reason": reason,
            "business_verification": "absent",
        }
        context.last_output = output
        return AdapterResult(
            success=False,
            output=output,
            error=error,
            disposition=ExecutionDisposition.NOT_RUN,
        )
