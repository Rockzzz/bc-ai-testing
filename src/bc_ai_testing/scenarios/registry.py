"""In-memory registry of available test scenarios."""

from __future__ import annotations

from pathlib import Path

from bc_ai_testing.models.scenario import (
    FunctionalArea,
    OperationKind,
    ScenarioDefinition,
    ScenarioSummary,
)
from bc_ai_testing.scenarios.loader import ScenarioLoader

READONLY = {
    OperationKind.READ,
    OperationKind.QUERY,
    OperationKind.DISCOVER,
    OperationKind.VERIFY,
    OperationKind.REPORT,
}


class ScenarioRegistry:
    """Discover, cache, and query scenario definitions."""

    def __init__(self, root: Path, loader: ScenarioLoader | None = None) -> None:
        self.root = root
        self._loader = loader or ScenarioLoader()
        self._scenarios: dict[str, ScenarioDefinition] = {}

    def reload(self) -> int:
        self._scenarios.clear()
        for path in self._loader.discover(self.root):
            scenario = self._loader.load_file(path)
            if scenario.id in self._scenarios:
                raise ValueError(
                    f"Duplicate scenario id '{scenario.id}' in {path}"
                )
            self._scenarios[scenario.id] = scenario
        return len(self._scenarios)

    def get(self, scenario_id: str) -> ScenarioDefinition | None:
        return self._scenarios.get(scenario_id)

    def require(self, scenario_id: str) -> ScenarioDefinition:
        scenario = self.get(scenario_id)
        if scenario is None:
            raise KeyError(f"Unknown scenario id: {scenario_id}")
        return scenario

    def list(
        self,
        area: FunctionalArea | str | None = None,
        tag: str | None = None,
        query: str | None = None,
    ) -> list[ScenarioSummary]:
        results: list[ScenarioSummary] = []
        area_value = area.value if isinstance(area, FunctionalArea) else area
        q = (query or "").strip().lower()

        for scenario in self._scenarios.values():
            if area_value and scenario.area.value != area_value:
                continue
            if tag and tag not in scenario.tags:
                continue
            if q:
                haystack = f"{scenario.id} {scenario.name} {scenario.description}".lower()
                if q not in haystack:
                    continue
            results.append(self._to_summary(scenario))
        return sorted(results, key=lambda s: (s.area.value, s.id))

    def search_natural_language(self, request: str, limit: int = 10) -> list[ScenarioSummary]:
        """Simple keyword ranking against scenario text for NL discovery."""
        tokens = {t.lower() for t in request.replace(",", " ").split() if len(t) > 2}
        scored: list[tuple[int, ScenarioSummary]] = []
        for scenario in self._scenarios.values():
            haystack = (
                f"{scenario.id} {scenario.name} {scenario.description} "
                f"{scenario.area.value} {' '.join(scenario.tags)}"
            ).lower()
            score = sum(1 for token in tokens if token in haystack)
            if score:
                scored.append((score, self._to_summary(scenario)))
        scored.sort(key=lambda item: (-item[0], item[1].id))
        return [summary for _, summary in scored[:limit]]

    @staticmethod
    def _to_summary(scenario: ScenarioDefinition) -> ScenarioSummary:
        mutating = any(step.operation not in READONLY for step in scenario.steps)
        adapters = scenario.adapters or sorted(
            {step.adapter for step in scenario.steps},
            key=lambda a: a.value,
        )
        return ScenarioSummary(
            id=scenario.id,
            name=scenario.name,
            description=scenario.description,
            area=scenario.area,
            tags=scenario.tags,
            step_count=len(scenario.steps),
            adapters=adapters,
            mutating=mutating,
        )
