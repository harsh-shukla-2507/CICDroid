"""Load and expose project configuration from config.yaml."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

import yaml


@dataclass(frozen=True)
class OllamaConfig:
    model: str = "qwen2.5-coder:7b"
    base_url: str = "http://localhost:11434"


@dataclass(frozen=True)
class WorkflowConfig:
    max_iterations: int = 5
    test_timeout_seconds: int = 120
    deploy_timeout_seconds: int = 30
    deploy_port: int = 3000


@dataclass(frozen=True)
class WorkspaceConfig:
    path: str = "./workspace"

    @property
    def resolved_path(self) -> Path:
        return Path(self.path).resolve()


@dataclass(frozen=True)
class AppConfig:
    ollama: OllamaConfig = field(default_factory=OllamaConfig)
    workflow: WorkflowConfig = field(default_factory=WorkflowConfig)
    workspace: WorkspaceConfig = field(default_factory=WorkspaceConfig)


def load_config(config_path: str | None = None) -> AppConfig:
    """Read *config.yaml* and return a typed ``AppConfig`` instance."""
    if config_path is None:
        config_path = os.environ.get(
            "CICDROID_CONFIG",
            str(Path(__file__).resolve().parent.parent / "config.yaml"),
        )

    path = Path(config_path)
    if not path.exists():
        return AppConfig()

    with open(path, "r") as fh:
        raw: dict = yaml.safe_load(fh) or {}

    return AppConfig(
        ollama=OllamaConfig(**raw.get("ollama", {})),
        workflow=WorkflowConfig(**raw.get("workflow", {})),
        workspace=WorkspaceConfig(**raw.get("workspace", {})),
    )
