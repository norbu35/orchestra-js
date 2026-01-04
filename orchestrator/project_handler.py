from __future__ import annotations

import json
import logging
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)


@dataclass
class ProjectConfig:
    name: str
    path: str
    opencode_port: int = 4096
    orchestrator_port: int = 8000
    web_port: int = 5173
    created_at: str = ""
    last_opened: str = ""
    is_active: bool = False


@dataclass
class ProjectRegistry:
    projects: dict[str, ProjectConfig] = field(default_factory=dict)
    active_project: str | None = None

    def add_project(self, project: ProjectConfig) -> None:
        self.projects[project.name] = project

    def remove_project(self, name: str) -> bool:
        if name in self.projects:
            del self.projects[name]
            if self.active_project == name:
                self.active_project = None
            return True
        return False

    def get_project(self, name: str) -> ProjectConfig | None:
        return self.projects.get(name)

    def get_project_by_path(self, path: str) -> ProjectConfig | None:
        for project in self.projects.values():
            if project.path == path:
                return project
        return None

    def set_active(self, name: str) -> bool:
        if name in self.projects:
            self.active_project = name
            return True
        return False

    def list_projects(self) -> list[ProjectConfig]:
        return list(self.projects.values())

    def to_dict(self) -> dict[str, Any]:
        return {
            "projects": {
                name: {
                    "name": p.name,
                    "path": p.path,
                    "opencode_port": p.opencode_port,
                    "orchestrator_port": p.orchestrator_port,
                    "web_port": p.web_port,
                    "created_at": p.created_at,
                    "last_opened": p.last_opened,
                    "is_active": p.is_active,
                }
                for name, p in self.projects.items()
            },
            "active_project": self.active_project,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> ProjectRegistry:
        registry = cls()
        projects_data = data.get("projects", {})
        for name, p_data in projects_data.items():
            registry.projects[name] = ProjectConfig(
                name=p_data["name"],
                path=p_data["path"],
                opencode_port=p_data.get("opencode_port", 4096),
                orchestrator_port=p_data.get("orchestrator_port", 8000),
                web_port=p_data.get("web_port", 5173),
                created_at=p_data.get("created_at", ""),
                last_opened=p_data.get("last_opened", ""),
                is_active=p_data.get("is_active", False),
            )
        registry.active_project = data.get("active_project")
        return registry


class ProjectHandler:
    def __init__(self, registry_path: str | None = None):
        if registry_path is None:
            self.registry_path = Path.home() / ".config" / "orchestra" / "projects.json"
        else:
            self.registry_path = Path(registry_path)
        self.registry = self._load_registry()

    def _load_registry(self) -> ProjectRegistry:
        if self.registry_path.exists():
            try:
                with open(self.registry_path) as f:
                    data = json.load(f)
                return ProjectRegistry.from_dict(data)
            except (json.JSONDecodeError, KeyError) as e:
                logger.warning(f"Failed to load project registry: {e}")
        return ProjectRegistry()

    def _save_registry(self) -> None:
        self.registry_path.parent.mkdir(parents=True, exist_ok=True)
        with open(self.registry_path, "w") as f:
            json.dump(self.registry.to_dict(), f, indent=2)

    def is_orchestra_project(self, path: str) -> bool:
        project_path = Path(path)
        config_file = project_path / ".orchestra" / "config"
        env_file = project_path / ".env"
        return config_file.exists() or env_file.exists()

    def discover_projects(self, search_paths: list[str]) -> list[dict[str, str]]:
        discovered = []
        for search_path in search_paths:
            base = Path(search_path)
            if not base.exists():
                continue
            for item in base.iterdir():
                if item.is_dir() and self.is_orchestra_project(str(item)):
                    discovered.append({
                        "path": str(item.resolve()),
                        "name": item.name,
                    })
        return discovered

    def register_project(
        self,
        path: str,
        name: str | None = None,
        opencode_port: int = 4096,
        orchestrator_port: int = 8000,
        web_port: int = 5173,
    ) -> ProjectConfig:
        from datetime import datetime
        import uuid

        project_path = Path(path).expanduser().resolve()
        if not self.is_orchestra_project(str(project_path)):
            raise ValueError(f"Path is not an Orchestra project: {path}")

        if name is None:
            name = project_path.name

        existing = self.registry.get_project(name)
        if existing and existing.path != str(project_path):
            name = f"{name}_{uuid.uuid4().hex[:8]}"

        project = ProjectConfig(
            name=name,
            path=str(project_path),
            opencode_port=opencode_port,
            orchestrator_port=orchestrator_port,
            web_port=web_port,
            created_at=datetime.utcnow().isoformat(),
        )
        self.registry.add_project(project)
        self._save_registry()
        logger.info(f"Registered project: {name} at {project_path}")
        return project

    def unregister_project(self, name: str) -> bool:
        result = self.registry.remove_project(name)
        if result:
            self._save_registry()
            logger.info(f"Unregistered project: {name}")
        return result

    def list_projects(self) -> list[dict[str, Any]]:
        return [
            {
                "name": p.name,
                "path": p.path,
                "opencode_port": p.opencode_port,
                "orchestrator_port": p.orchestrator_port,
                "web_port": p.web_port,
                "created_at": p.created_at,
                "last_opened": p.last_opened,
                "is_active": p.is_active,
            }
            for p in self.registry.list_projects()
        ]

    def get_active_project(self) -> dict[str, Any] | None:
        active_name = self.registry.active_project
        if active_name:
            project = self.registry.get_project(active_name)
            if project:
                return {
                    "name": project.name,
                    "path": project.path,
                    "opencode_port": project.opencode_port,
                    "orchestrator_port": project.orchestrator_port,
                    "web_port": project.web_port,
                }
        return None

    def set_active_project(self, name: str) -> bool:
        result = self.registry.set_active(name)
        if result:
            self._save_registry()
        return result

    def update_last_opened(self, name: str) -> bool:
        from datetime import datetime

        project = self.registry.get_project(name)
        if project:
            project.last_opened = datetime.utcnow().isoformat()
            self._save_registry()
            return True
        return False

    def get_project_ports(self, name: str) -> dict[str, int] | None:
        project = self.registry.get_project(name)
        if project:
            return {
                "opencode": project.opencode_port,
                "orchestrator": project.orchestrator_port,
                "web": project.web_port,
            }
        return None
