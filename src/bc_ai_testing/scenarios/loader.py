"""Load scenario definitions from YAML/JSON files."""

from __future__ import annotations

import json
from pathlib import Path

import yaml

from bc_ai_testing.models.scenario import ScenarioDefinition


class ScenarioLoader:
    """Parse scenario files into validated ScenarioDefinition models."""

    SUPPORTED_SUFFIXES = {".yaml", ".yml", ".json"}

    def load_file(self, path: Path) -> ScenarioDefinition:
        if path.suffix.lower() not in self.SUPPORTED_SUFFIXES:
            raise ValueError(f"Unsupported scenario format: {path}")
        text = path.read_text(encoding="utf-8")
        if path.suffix.lower() == ".json":
            raw = json.loads(text)
        else:
            raw = yaml.safe_load(text)
        if not isinstance(raw, dict):
            raise ValueError(f"Scenario root must be a mapping: {path}")
        return ScenarioDefinition.model_validate(raw)

    def discover(self, root: Path) -> list[Path]:
        if not root.exists():
            return []
        files: list[Path] = []
        for suffix in self.SUPPORTED_SUFFIXES:
            files.extend(root.rglob(f"*{suffix}"))
        return sorted({p.resolve() for p in files if p.is_file()})
