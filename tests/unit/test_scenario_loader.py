from pathlib import Path

from bc_ai_testing.scenarios.loader import ScenarioLoader
from bc_ai_testing.scenarios.registry import ScenarioRegistry


def test_load_all_bundled_scenarios(scenarios_dir: Path) -> None:
    loader = ScenarioLoader()
    files = loader.discover(scenarios_dir)
    assert len(files) >= 7
    for path in files:
        scenario = loader.load_file(path)
        assert scenario.id
        assert scenario.steps


def test_registry_search(scenarios_dir: Path) -> None:
    registry = ScenarioRegistry(scenarios_dir)
    assert registry.reload() >= 7
    sales = registry.list(area="sales")
    assert any(s.id == "sales.order.release" for s in sales)
    matches = registry.search_natural_language("release sales order GL")
    assert matches
    assert matches[0].id in {"sales.order.release", "finance.gl.entries.query"}
